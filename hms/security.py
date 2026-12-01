"""Security primitives: TOTP two-step login, password policy, token hashing,
rate limiting and symmetric encryption (stdlib + `cryptography`)."""
import base64
import hashlib
import hmac
import re
import secrets
import struct
import threading
import time
from collections import defaultdict, deque
from urllib.parse import quote

# ------------------------------------------------------------------ TOTP (RFC 6238)
TOTP_STEP = 30
TOTP_DIGITS = 6


def new_totp_secret():
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def _b32decode(secret):
    s = secret.upper().replace(" ", "")
    return base64.b32decode(s + "=" * (-len(s) % 8))


def totp(secret, for_time=None, step=TOTP_STEP, digits=TOTP_DIGITS):
    counter = int((for_time if for_time is not None else time.time()) // step)
    digest = hmac.new(_b32decode(secret), struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = (struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % (10 ** digits)
    return str(code).zfill(digits)


def verify_totp(secret, code, window=1, for_time=None):
    """Accept the current code and +/- `window` steps to allow for clock drift."""
    code = re.sub(r"\s", "", str(code or ""))
    if not secret or not re.fullmatch(r"\d{6}", code):
        return False
    now = for_time if for_time is not None else time.time()
    return any(hmac.compare_digest(totp(secret, now + i * TOTP_STEP), code) for i in range(-window, window + 1))


def otpauth_uri(secret, account, issuer):
    label = quote(f"{issuer}:{account}")
    return f"otpauth://totp/{label}?secret={secret}&issuer={quote(issuer)}&algorithm=SHA1&digits=6&period=30"


# ------------------------------------------------------------------ passwords
COMMON_PASSWORDS = {"password", "password1", "123456789012", "qwertyuiop12", "admin1234567", "welcome12345",
                    "hospital1234", "dubai1234567", "letmein12345"}


def password_problems(password, username="", min_length=12):
    problems = []
    p = password or ""
    if len(p) < min_length:
        problems.append(f"at least {min_length} characters")
    if not re.search(r"[a-z]", p):
        problems.append("a lowercase letter")
    if not re.search(r"[A-Z]", p):
        problems.append("an uppercase letter")
    if not re.search(r"\d", p):
        problems.append("a number")
    if not re.search(r"[^A-Za-z0-9]", p):
        problems.append("a symbol")
    if username and username.lower() in p.lower():
        problems.append("must not contain the username")
    if p.lower() in COMMON_PASSWORDS:
        problems.append("must not be a common password")
    return problems


# ------------------------------------------------------------------ tokens
def hash_token(token):
    return hashlib.sha256(token.encode()).hexdigest()


def new_token():
    return secrets.token_urlsafe(32)


# ------------------------------------------------------------------ rate limiting
class RateLimiter:
    """Sliding-window limiter kept in process memory.

    Good for a single server process; behind several workers use a shared store
    (e.g. Redis) or limit at the reverse proxy as well.
    """

    def __init__(self):
        self._hits = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key, limit, window_seconds=60):
        now = time.monotonic()
        with self._lock:
            q = self._hits[key]
            while q and q[0] <= now - window_seconds:
                q.popleft()
            if len(q) >= limit:
                return False
            q.append(now)
            return True

    def reset(self):
        with self._lock:
            self._hits.clear()


# ------------------------------------------------------------------ encryption
def fernet_from_secret(secret_key):
    """Derive a Fernet key from the app secret (used for MFA secrets at rest)."""
    from cryptography.fernet import Fernet
    key = base64.urlsafe_b64encode(hashlib.sha256(("hms-field-key:" + secret_key).encode()).digest())
    return Fernet(key)


def encrypt_field(secret_key, value):
    return fernet_from_secret(secret_key).encrypt(value.encode()).decode() if value else value


def decrypt_field(secret_key, value):
    return fernet_from_secret(secret_key).decrypt(value.encode()).decode() if value else value
