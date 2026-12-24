"""Market profiles: everything that differs between countries lives here.

Select with HMS_MARKET=AE (UAE, default) or HMS_MARKET=IN (India). Business code
asks `market.current()` instead of hard-coding a country.
"""
from dataclasses import dataclass, field
from pathlib import Path

from . import india, uae

BASE_DIR = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Market:
    code: str
    country: str
    currency: str
    locale: str                      # for number/currency formatting in the browser
    tax_name: str                    # VAT / GST
    tax_id_label: str                # TRN / GSTIN
    timezone: str
    regulator: str
    hie: str                         # national health information exchange
    languages: tuple                 # chat/UI languages, first = default
    clinic_days: tuple               # Python weekday numbers
    id_field: str                    # patients column holding the national health ID
    id_label: dict                   # per language
    id_hint: dict                    # what the receptionist asks for, per language
    emergency: dict                  # emergency instruction, per language
    bring: dict                      # what to bring to an appointment, per language
    contact: str
    regions: tuple
    region_label: str
    knowledge_dir: str
    tax_by_category: dict = field(default_factory=dict)
    default_facility: str = ""
    icd_system: str = "ICD-10-CM"
    default_address: str = ""

    # ---- behaviour that differs by market
    def normalize_phone(self, value):
        return (uae.normalize_uae_phone if self.code == "AE" else india.normalize_in_phone)(value)

    def normalize_id(self, value):
        return (uae.normalize_emirates_id if self.code == "AE" else india.normalize_abha_number)(value)

    def service_tax(self, service):
        if service.get("tax_rate") is not None:
            return float(service["tax_rate"])
        return self.tax_by_category.get(service.get("vat_category"), 0.0)

    def medicine_tax(self, medicine):
        if medicine.get("tax_rate") is not None:
            return float(medicine["tax_rate"])
        if self.code == "AE":
            return 0.0 if medicine.get("mohap_registered") else uae.VAT_STANDARD_RATE
        return india.GST_MEDICINE_DEFAULT

    def room_tax(self, daily_rate, ward_type):
        return 0.0 if self.code == "AE" else india.room_gst_rate(daily_rate, ward_type)

    def tax_breakdown(self, tax_amount):
        """India splits intra-state GST equally into CGST + SGST."""
        if self.code == "IN":
            half = uae.money(tax_amount / 2)
            return {"CGST": half, "SGST": uae.money(tax_amount - half)}
        return {"VAT": uae.money(tax_amount)}

    def text(self, table, lang):
        return table.get(lang) or table["en"]


UAE = Market(
    code="AE", country="United Arab Emirates", currency="AED", locale="en-AE", tax_name="VAT", tax_id_label="TRN",
    timezone="Asia/Dubai", regulator="DHA", hie="NABIDH", languages=("en", "ar"), clinic_days=(0, 1, 2, 3, 4, 5),
    id_field="emirates_id",
    id_label={"en": "Emirates ID", "ar": "الهوية الإماراتية"},
    id_hint={"en": "your Emirates ID (784-XXXX-XXXXXXX-X), UAE mobile number, or MRN",
             "ar": "رقم الهوية الإماراتية أو رقم الهاتف المتحرك أو رقم الملف الطبي"},
    emergency={"en": "call 998", "ar": "اتصل بالرقم 998"},
    bring={"en": "your Emirates ID and insurance card", "ar": "الهوية الإماراتية وبطاقة التأمين"},
    contact="800-HOSPITAL", regions=tuple(uae.EMIRATES), region_label="Emirate",
    knowledge_dir=str(BASE_DIR / "knowledge"),
    tax_by_category={"zero": 0.0, "exempt": 0.0, "standard": uae.VAT_STANDARD_RATE},
    default_facility="Al Noor Smart Hospital", icd_system="ICD-10-CM",
    default_address="Sheikh Zayed Road, Al Barsha, Dubai, UAE",
)

INDIA = Market(
    code="IN", country="India", currency="INR", locale="en-IN", tax_name="GST", tax_id_label="GSTIN",
    timezone="Asia/Kolkata", regulator="NHA (ABDM)", hie="ABDM", languages=("en", "hi", "mr", "ar"),
    clinic_days=(0, 1, 2, 3, 4, 5), id_field="abha_number",
    id_label={"en": "ABHA number", "hi": "आभा (ABHA) नंबर", "mr": "आभा (ABHA) क्रमांक", "ar": "رقم ABHA"},
    id_hint={"en": "your ABHA number (14 digits), mobile number, or MRN",
             "hi": "अपना आभा (ABHA) नंबर (14 अंक), मोबाइल नंबर या MRN",
             "mr": "तुमचा आभा (ABHA) क्रमांक (14 अंक), मोबाइल नंबर किंवा MRN",
             "ar": "رقم ABHA أو رقم الهاتف المتحرك أو رقم الملف الطبي"},
    emergency={"en": "call 108 (ambulance) or 112", "hi": "108 (एम्बुलेंस) या 112 पर कॉल करें",
               "mr": "108 (रुग्णवाहिका) किंवा 112 वर कॉल करा",
               "ar": "اتصل بالرقم 108 (الإسعاف) أو 112"},
    bring={"en": "a photo ID, your ABHA card (if you have one) and your insurance or Ayushman card",
           "hi": "फोटो पहचान पत्र, आभा कार्ड (यदि हो) और बीमा या आयुष्मान कार्ड",
           "mr": "फोटो ओळखपत्र, आभा कार्ड (असल्यास) आणि विमा किंवा आयुष्मान कार्ड",
           "ar": "إثبات الهوية وبطاقة التأمين"},
    contact="1800-000-0000", regions=tuple(india.STATES), region_label="State",
    knowledge_dir=str(BASE_DIR / "knowledge_in"),
    tax_by_category={"zero": 0.0, "exempt": 0.0, "standard": india.GST_STANDARD},
    default_facility="Sanjeevani Smart Hospital", icd_system="ICD-10 (WHO)",
    default_address="Baner Road, Pune, Maharashtra 411045",
)

MARKETS = {"AE": UAE, "IN": INDIA}


def get(code):
    return MARKETS.get((code or "AE").upper(), UAE)


def current():
    """Market of the running app (UAE outside an app context, e.g. unit tests)."""
    try:
        from flask import current_app
        return get(current_app.config.get("MARKET"))
    except RuntimeError:
        return UAE


def knowledge_dir():
    from flask import current_app
    return current_app.config.get("KNOWLEDGE_DIR") or current().knowledge_dir


def apply_defaults(config):
    """Fill settings the operator didn't set from the market profile."""
    m = get(config.get("MARKET"))
    config["MARKET"] = m.code
    defaults = {"FACILITY_NAME": m.default_facility, "REGULATOR": m.regulator, "TIMEZONE": m.timezone,
                "FACILITY_ADDRESS": m.default_address, "FACILITY_PHONE": m.contact,
                "CURRENCY": m.currency, "DEFAULT_LANGUAGE": m.languages[0], "CLINIC_DAYS": list(m.clinic_days)}
    for k, v in defaults.items():
        if config.get(k) in (None, ""):
            config[k] = v
    if m.code == "IN" and not config.get("PHARMACY_DRUG_LICENSE"):
        config["PHARMACY_DRUG_LICENSE"] = "MH-PUN-000000 (20B) / MH-PUN-000001 (21B) [demo]"
    return m


def use_local_time(config):
    """Run the process on the hospital's time zone so 'now' matches the clinic clock.
    Cloud servers run on UTC, which would shift every slot by hours (Dubai +4, India +5:30)."""
    import os
    import time
    tz = config.get("TIMEZONE")
    if tz and hasattr(time, "tzset"):
        os.environ["TZ"] = tz
        time.tzset()
