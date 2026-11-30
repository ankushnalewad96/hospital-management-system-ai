from hms.uae import make_emirates_id, money, normalize_emirates_id, normalize_uae_phone, vat_rate_for


def test_emirates_id_roundtrip():
    eid = make_emirates_id(1990, 1234567)
    assert normalize_emirates_id(eid) == eid
    assert normalize_emirates_id(eid.replace("-", "")) == eid


def test_emirates_id_rejects_bad_checksum_and_prefix():
    eid = make_emirates_id(1990, 1234567)
    bad = eid[:-1] + str((int(eid[-1]) + 1) % 10)
    assert normalize_emirates_id(bad) is None
    assert normalize_emirates_id("123-1990-1234567-1") is None
    assert normalize_emirates_id("") is None


def test_uae_phone_formats():
    for raw in ("0501234567", "501234567", "+971 50 123 4567", "00971501234567", "971-50-123-4567"):
        assert normalize_uae_phone(raw) == "+971501234567"
    assert normalize_uae_phone("043334444") == "+97143334444"
    assert normalize_uae_phone("12345") is None


def test_vat_rates():
    assert vat_rate_for("zero") == 0
    assert vat_rate_for("standard") == 0.05
    assert money(10.005) == 10.01
