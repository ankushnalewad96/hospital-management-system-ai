"""Application configuration.

All settings can be overridden with environment variables (or a .env file).
Defaults are tuned for a DHA-licensed facility in Dubai.
"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _bool(name, default):
    return os.environ.get(name, "1" if default else "0").lower() in ("1", "true", "yes", "on")


class Config:
    ENV = os.environ.get("HMS_ENV", "development")  # development | production
    SECRET_KEY = os.environ.get("HMS_SECRET_KEY", "change-me-in-production")

    # Database: HMS_DATABASE_URL=postgresql://... for production; SQLite file otherwise
    DATABASE_URL = os.environ.get("HMS_DATABASE_URL", "")
    DATABASE = os.environ.get("HMS_DATABASE", str(BASE_DIR / "instance" / "hms.sqlite3"))
    KNOWLEDGE_DIR = os.environ.get("HMS_KNOWLEDGE_DIR")  # default comes from the market profile
    BACKUP_DIR = os.environ.get("HMS_BACKUP_DIR", str(BASE_DIR / "instance" / "backups"))
    BACKUP_KEY = os.environ.get("HMS_BACKUP_KEY", "")          # Fernet key; see `flask --app run backup-key`
    BACKUP_RETENTION_DAYS = int(os.environ.get("HMS_BACKUP_RETENTION_DAYS", 35))

    # Market: AE (UAE) or IN (India). Settings left empty below are filled from hms/market.py.
    MARKET = os.environ.get("HMS_MARKET", "AE").upper()

    # Facility settings
    FACILITY_NAME = os.environ.get("HMS_FACILITY_NAME")
    FACILITY_LICENSE_NO = os.environ.get("HMS_FACILITY_LICENSE_NO", "DHA-F-0000000")
    REGULATOR = os.environ.get("HMS_REGULATOR")
    EMIRATE = os.environ.get("HMS_EMIRATE", "Dubai")
    TIMEZONE = os.environ.get("HMS_TIMEZONE")
    CURRENCY = None
    TRN = os.environ.get("HMS_TRN", "100000000000003")  # UAE VAT Tax Registration Number
    GSTIN = os.environ.get("HMS_GSTIN", "27AAAAA0000A1Z5")  # India GST registration (demo value)
    FACILITY_ADDRESS = os.environ.get("HMS_FACILITY_ADDRESS")
    FACILITY_PHONE = os.environ.get("HMS_FACILITY_PHONE")
    PHARMACY_DRUG_LICENSE = os.environ.get("HMS_PHARMACY_DRUG_LICENSE")  # India: Form 20/21 numbers
    UPI_VPA = os.environ.get("HMS_UPI_VPA", "")  # e.g. hospital@bank; shows a UPI pay link on bills
    AVG_CONSULT_MINUTES = int(os.environ.get("HMS_AVG_CONSULT_MINUTES", 10))  # OPD wait estimate
    BED_DAY_GRACE_HOURS = float(os.environ.get("HMS_BED_DAY_GRACE_HOURS", 2))  # bed charged per 24 h after this grace

    # SMS (India: TRAI DLT registration needed; template text must match the registered template)
    SMS_ENABLED = _bool("HMS_SMS_ENABLED", False)
    SMS_PROVIDER = os.environ.get("HMS_SMS_PROVIDER", "log")  # log | http
    SMS_HTTP_URL = os.environ.get("HMS_SMS_HTTP_URL", "")
    SMS_API_KEY = os.environ.get("HMS_SMS_API_KEY", "")
    SMS_SENDER_ID = os.environ.get("HMS_SMS_SENDER_ID", "HOSPTL")
    SMS_DLT_ENTITY_ID = os.environ.get("HMS_SMS_DLT_ENTITY_ID", "")
    SMS_DLT_TEMPLATES = os.environ.get("HMS_SMS_DLT_TEMPLATES", "{}")  # JSON: {"token": "1107...", ...}
    DEFAULT_LANGUAGE = os.environ.get("HMS_DEFAULT_LANGUAGE")

    CLINIC_DAYS = None
    CLINIC_OPEN_HOUR = int(os.environ.get("HMS_CLINIC_OPEN_HOUR", 8))
    CLINIC_CLOSE_HOUR = int(os.environ.get("HMS_CLINIC_CLOSE_HOUR", 20))
    SLOT_MINUTES = int(os.environ.get("HMS_SLOT_MINUTES", 20))
    SEED_DEMO_DATA = _bool("HMS_SEED_DEMO_DATA", True)
    # Public demo: shows a "fictional data" banner and the demo logins, and blocks
    # account changes and lockouts so visitors can't take over or lock demo users.
    DEMO_MODE = _bool("HMS_DEMO_MODE", False)
    # With several server processes, run `flask --app run migrate` once per deploy and set this to 0
    AUTO_MIGRATE = _bool("HMS_AUTO_MIGRATE", True)
    TESTING = False

    # Security
    TOKEN_TTL_HOURS = int(os.environ.get("HMS_TOKEN_TTL_HOURS", 12))
    TOKEN_IDLE_MINUTES = int(os.environ.get("HMS_TOKEN_IDLE_MINUTES", 30))
    PASSWORD_MIN_LENGTH = int(os.environ.get("HMS_PASSWORD_MIN_LENGTH", 12))
    PASSWORD_MAX_AGE_DAYS = int(os.environ.get("HMS_PASSWORD_MAX_AGE_DAYS", 90))  # 0 disables expiry
    LOCKOUT_THRESHOLD = int(os.environ.get("HMS_LOCKOUT_THRESHOLD", 5))
    LOCKOUT_MINUTES = int(os.environ.get("HMS_LOCKOUT_MINUTES", 15))
    # Roles that must use two-step login (TOTP authenticator app). Empty = optional for everyone.
    MFA_REQUIRED_ROLES = [r for r in os.environ.get("HMS_MFA_REQUIRED_ROLES", "").split(",") if r]
    MFA_ISSUER = os.environ.get("HMS_MFA_ISSUER", "HMS")
    RATE_LIMIT_PUBLIC_PER_MIN = int(os.environ.get("HMS_RATE_LIMIT_PUBLIC_PER_MIN", 30))
    RATE_LIMIT_LOGIN_PER_MIN = int(os.environ.get("HMS_RATE_LIMIT_LOGIN_PER_MIN", 10))

    # WhatsApp Cloud API (Meta)
    WHATSAPP_ENABLED = _bool("HMS_WHATSAPP_ENABLED", False)
    WHATSAPP_VERIFY_TOKEN = os.environ.get("HMS_WHATSAPP_VERIFY_TOKEN", "")
    WHATSAPP_APP_SECRET = os.environ.get("HMS_WHATSAPP_APP_SECRET", "")
    WHATSAPP_ACCESS_TOKEN = os.environ.get("HMS_WHATSAPP_ACCESS_TOKEN", "")
    WHATSAPP_PHONE_NUMBER_ID = os.environ.get("HMS_WHATSAPP_PHONE_NUMBER_ID", "")
    WHATSAPP_GRAPH_VERSION = os.environ.get("HMS_WHATSAPP_GRAPH_VERSION", "v24.0")
    WHATSAPP_REMINDER_TEMPLATE = os.environ.get("HMS_WHATSAPP_REMINDER_TEMPLATE", "appointment_reminder")
    WHATSAPP_REMINDER_TEMPLATE_LANG_EN = os.environ.get("HMS_WHATSAPP_REMINDER_TEMPLATE_LANG_EN", "en")
    WHATSAPP_REMINDER_TEMPLATE_LANG_AR = os.environ.get("HMS_WHATSAPP_REMINDER_TEMPLATE_LANG_AR", "ar")
    WHATSAPP_REMINDER_TEMPLATE_LANG_HI = os.environ.get("HMS_WHATSAPP_REMINDER_TEMPLATE_LANG_HI", "hi")


class TestConfig(Config):
    TESTING = True
    MARKET = "AE"
    FACILITY_NAME = None
    KNOWLEDGE_DIR = None
    ENV = "testing"
    DATABASE_URL = os.environ.get("HMS_TEST_DATABASE_URL", "")
    DATABASE = ":memory:"
    SEED_DEMO_DATA = True
    PASSWORD_MAX_AGE_DAYS = 0
    RATE_LIMIT_PUBLIC_PER_MIN = 10_000
    RATE_LIMIT_LOGIN_PER_MIN = 10_000
    SMS_ENABLED = True
    WHATSAPP_ENABLED = True
    WHATSAPP_VERIFY_TOKEN = "test-verify-token"
    WHATSAPP_APP_SECRET = "test-app-secret"
    WHATSAPP_ACCESS_TOKEN = "test-access-token"
    WHATSAPP_PHONE_NUMBER_ID = "123456789"
    BACKUP_KEY = ""
