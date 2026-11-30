"""Application configuration.

All settings can be overridden with environment variables (or a .env file).
Defaults are tuned for a DHA-licensed facility in Dubai.
"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


class Config:
    SECRET_KEY = os.environ.get("HMS_SECRET_KEY", "change-me-in-production")
    DATABASE = os.environ.get("HMS_DATABASE", str(BASE_DIR / "instance" / "hms.sqlite3"))
    KNOWLEDGE_DIR = os.environ.get("HMS_KNOWLEDGE_DIR", str(BASE_DIR / "knowledge"))

    # Facility / market settings
    FACILITY_NAME = os.environ.get("HMS_FACILITY_NAME", "Al Noor Smart Hospital")
    FACILITY_LICENSE_NO = os.environ.get("HMS_FACILITY_LICENSE_NO", "DHA-F-0000000")
    REGULATOR = os.environ.get("HMS_REGULATOR", "DHA")  # DHA | DOH | MOHAP
    EMIRATE = os.environ.get("HMS_EMIRATE", "Dubai")
    TIMEZONE = os.environ.get("HMS_TIMEZONE", "Asia/Dubai")
    CURRENCY = "AED"
    TRN = os.environ.get("HMS_TRN", "100000000000003")  # UAE VAT Tax Registration Number
    DEFAULT_LANGUAGE = os.environ.get("HMS_DEFAULT_LANGUAGE", "en")  # en | ar
    EMERGENCY_NUMBER = "998"  # UAE ambulance

    # Working week in the UAE is Monday-Friday (Python weekday 0-4); clinics often open Saturday.
    CLINIC_DAYS = [0, 1, 2, 3, 4, 5]
    CLINIC_OPEN_HOUR = int(os.environ.get("HMS_CLINIC_OPEN_HOUR", 8))
    CLINIC_CLOSE_HOUR = int(os.environ.get("HMS_CLINIC_CLOSE_HOUR", 20))
    SLOT_MINUTES = int(os.environ.get("HMS_SLOT_MINUTES", 20))

    TOKEN_TTL_HOURS = int(os.environ.get("HMS_TOKEN_TTL_HOURS", 12))
    SEED_DEMO_DATA = os.environ.get("HMS_SEED_DEMO_DATA", "1") == "1"
    TESTING = False


class TestConfig(Config):
    TESTING = True
    DATABASE = ":memory:"
    SEED_DEMO_DATA = True
