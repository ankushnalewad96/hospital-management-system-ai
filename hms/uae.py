"""UAE market helpers: identity validation, phone formats, VAT, currency.

VAT treatment (UAE Federal Tax Authority):
  * Preventive and treatment healthcare services ........ 0% (zero-rated)
  * Medicines/equipment listed by Cabinet Decision ....... 0%
  * Elective / cosmetic / non-treatment services ......... 5%
  * Unlisted medicines and other medical supplies ........ 5%
"""
import re
from datetime import date

VAT_STANDARD_RATE = 0.05
VAT_RATES = {"zero": 0.0, "standard": VAT_STANDARD_RATE, "exempt": 0.0}

EMIRATES = [
    "Abu Dhabi", "Dubai", "Sharjah", "Ajman", "Umm Al Quwain", "Ras Al Khaimah", "Fujairah",
]

# Health information exchange per regulator
HIE_BY_REGULATOR = {"DHA": "NABIDH", "DOH": "Malaffi", "MOHAP": "Riayati"}

_EID_RE = re.compile(r"^784-?(\d{4})-?(\d{7})-?(\d)$")


def _luhn_ok(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        n = int(ch)
        if i % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


def normalize_emirates_id(value):
    """Return Emirates ID as 784-YYYY-NNNNNNN-C or None if invalid.

    Format: 15 digits starting with 784 (UAE ISO code), a 4-digit birth year,
    a 7-digit serial and a Luhn check digit.
    """
    if not value:
        return None
    raw = re.sub(r"[\s]", "", str(value))
    m = _EID_RE.match(raw)
    if not m:
        return None
    year, serial, check = m.groups()
    digits = f"784{year}{serial}{check}"
    if not _luhn_ok(digits):
        return None
    if not (1900 <= int(year) <= date.today().year):
        return None
    return f"784-{year}-{serial}-{check}"


def make_emirates_id(year: int, serial: int) -> str:
    """Build a checksum-valid Emirates ID (used for demo/test data)."""
    body = f"784{year:04d}{serial:07d}"
    for check in range(10):
        if _luhn_ok(body + str(check)):
            return f"784-{year:04d}-{serial:07d}-{check}"
    raise ValueError("unreachable")


def normalize_uae_phone(value):
    """Normalise UAE numbers to E.164 (+971...). Returns None if not a UAE number.

    Accepts 05XXXXXXXX, 5XXXXXXXX, 9715XXXXXXXX, +9715XXXXXXXX, 009715XXXXXXXX,
    and landlines such as 04XXXXXXX.
    """
    if not value:
        return None
    digits = re.sub(r"\D", "", str(value))
    if digits.startswith("00971"):
        digits = digits[5:]
    elif digits.startswith("971"):
        digits = digits[3:]
    elif digits.startswith("0"):
        digits = digits[1:]
    # Mobile: 5X + 7 digits ; landline: area code (2,3,4,6,7,9) + 7 digits
    if re.fullmatch(r"5[0-9]\d{7}", digits) or re.fullmatch(r"[234679]\d{7}", digits):
        return "+971" + digits
    return None


def vat_rate_for(category: str) -> float:
    return VAT_RATES.get(category, VAT_STANDARD_RATE)


def money(amount) -> float:
    """Round to fils (2 dp) using half-up."""
    return float(f"{(amount or 0) + 1e-9:.2f}")


def format_aed(amount, lang="en") -> str:
    if lang == "ar":
        return f"{amount:,.2f} د.إ"
    return f"AED {amount:,.2f}"


def is_arabic(text: str) -> bool:
    return bool(re.search(r"[؀-ۿ]", text or ""))
