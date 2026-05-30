import pytest
from pace_intel.processing.normalize import (
    format_apn,
    normalize_apn,
    parse_date,
    parse_decimal,
)


def test_normalize_apn_strips_dashes():
    assert normalize_apn("123-456-789") == "123456789"


def test_normalize_apn_strips_spaces():
    assert normalize_apn("123 456 789") == "123456789"


def test_format_apn():
    assert format_apn("123456789") == "123-456-789"


def test_format_apn_with_dashes():
    assert format_apn("123-456-789") == "123-456-789"


def test_parse_date_iso():
    from datetime import date
    assert parse_date("2023-06-15") == date(2023, 6, 15)


def test_parse_date_slash():
    from datetime import date
    assert parse_date("06/15/2023") == date(2023, 6, 15)


def test_parse_date_none():
    assert parse_date(None) is None


def test_parse_decimal():
    from decimal import Decimal
    assert parse_decimal("$25,000.00") == Decimal("25000.00")


def test_parse_decimal_none():
    assert parse_decimal(None) is None


def test_parse_decimal_invalid():
    assert parse_decimal("N/A") is None
