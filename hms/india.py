"""India helpers: ABHA (Ayushman Bharat Health Account), Aadhaar masking, +91 phones, GST.

GST on healthcare (verify with a CA; rates as of the GST 2.0 changes of 22 Sep 2025):
  * Health care services by a clinical establishment / doctor ......... exempt
  * Room rent > Rs 5,000/day per patient, NOT ICU/CCU/ICCU/NICU ........ 5% (no ITC)
  * Most medicines ..................................................... 5%
  * Specified life-saving drugs ........................................ 0%
  * Cosmetic / non-treatment services .................................. 18%

Aadhaar: the full number must not be stored in normal databases (UIDAI Aadhaar
Data Vault circular). This system validates an Aadhaar number if a patient shows
one, then keeps ONLY the last 4 digits for identification. Use ABHA instead.
"""
import re

ROOM_GST_THRESHOLD = 5000.0
ROOM_GST_RATE = 0.05
GST_STANDARD = 0.18
GST_MEDICINE_DEFAULT = 0.05
NO_ROOM_GST_WARDS = {"icu"}  # ICU / CCU / ICCU / NICU are exempt whatever the rate

STATES = [
    "Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar", "Chhattisgarh", "Goa", "Gujarat", "Haryana",
    "Himachal Pradesh", "Jharkhand", "Karnataka", "Kerala", "Madhya Pradesh", "Maharashtra", "Manipur",
    "Meghalaya", "Mizoram", "Nagaland", "Odisha", "Punjab", "Rajasthan", "Sikkim", "Tamil Nadu", "Telangana",
    "Tripura", "Uttar Pradesh", "Uttarakhand", "West Bengal", "Andaman and Nicobar Islands", "Chandigarh",
    "Dadra and Nagar Haveli and Daman and Diu", "Delhi", "Jammu and Kashmir", "Ladakh", "Lakshadweep", "Puducherry",
]

# ---------------------------------------------------------------- ABHA
_ABHA_RE = re.compile(r"^\d{14}$")
_ABHA_ADDR_RE = re.compile(r"^[a-z0-9][a-z0-9._]{2,31}@(abdm|sbx)$")


def normalize_abha_number(value):
    """14-digit ABHA number -> 'XX-XXXX-XXXX-XXXX', or None if not 14 digits."""
    if not value:
        return None
    digits = re.sub(r"[\s-]", "", str(value))
    if not _ABHA_RE.match(digits):
        return None
    return f"{digits[:2]}-{digits[2:6]}-{digits[6:10]}-{digits[10:]}"


def normalize_abha_address(value):
    """ABHA address like 'priya.sharma@abdm' (sandbox: '@sbx'); lower-cased, or None."""
    if not value:
        return None
    v = str(value).strip().lower()
    return v if _ABHA_ADDR_RE.match(v) else None


# ---------------------------------------------------------------- Aadhaar (Verhoeff checksum)
_D = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 2, 3, 4, 0, 6, 7, 8, 9, 5], [2, 3, 4, 0, 1, 7, 8, 9, 5, 6],
      [3, 4, 0, 1, 2, 8, 9, 5, 6, 7], [4, 0, 1, 2, 3, 9, 5, 6, 7, 8], [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
      [6, 5, 9, 8, 7, 1, 0, 4, 3, 2], [7, 6, 5, 9, 8, 2, 1, 0, 4, 3], [8, 7, 6, 5, 9, 3, 2, 1, 0, 4],
      [9, 8, 7, 6, 5, 4, 3, 2, 1, 0]]
_P = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 5, 7, 6, 2, 8, 3, 0, 9, 4], [5, 8, 0, 3, 7, 9, 6, 1, 4, 2],
      [8, 9, 1, 6, 0, 4, 3, 5, 2, 7], [9, 4, 5, 3, 1, 2, 6, 8, 7, 0], [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
      [2, 7, 9, 3, 8, 0, 6, 4, 1, 5], [7, 0, 4, 6, 9, 1, 3, 2, 5, 8]]
_INV = [0, 4, 3, 2, 1, 5, 6, 7, 8, 9]


def _verhoeff_ok(digits):
    c = 0
    for i, ch in enumerate(reversed(digits)):
        c = _D[c][_P[i % 8][int(ch)]]
    return c == 0


def make_aadhaar(body11):
    """Append a Verhoeff check digit to 11 digits (demo/test data only)."""
    c = 0
    for i, ch in enumerate(reversed(body11)):
        c = _D[c][_P[(i + 1) % 8][int(ch)]]
    return body11 + str(_INV[c])


def aadhaar_last4(value):
    """Validate a full Aadhaar number and return ONLY its last 4 digits (never store the rest)."""
    if not value:
        return None
    digits = re.sub(r"[\s-]", "", str(value))
    if not re.fullmatch(r"[2-9]\d{11}", digits) or not _verhoeff_ok(digits):
        return None
    return digits[-4:]


def mask_aadhaar(last4):
    return f"XXXX-XXXX-{last4}" if last4 else None


# ---------------------------------------------------------------- phones
def normalize_in_phone(value):
    """Indian mobile to E.164 (+91XXXXXXXXXX). Accepts 98XXXXXXXX, 098..., 91..., +91 ..."""
    if not value:
        return None
    digits = re.sub(r"\D", "", str(value))
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if re.fullmatch(r"[6-9]\d{9}", digits):
        return "+91" + digits
    return None


def room_gst_rate(daily_rate, ward_type):
    """5% GST on non-ICU room rent above Rs 5,000 per day; otherwise exempt."""
    if ward_type in NO_ROOM_GST_WARDS:
        return 0.0
    return ROOM_GST_RATE if float(daily_rate) > ROOM_GST_THRESHOLD else 0.0


def is_devanagari(text):
    return bool(re.search(r"[\u0900-\u097F]", text or ""))
