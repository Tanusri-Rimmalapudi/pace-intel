import pytest
from pace_intel.processing.normalize import normalize_recorder_document, normalize_pace_assessment


def test_normalize_recorder_document_basic():
    raw = {
        "document_number": " 2023-0123456 ",
        "recording_date": "2023-08-01",
        "document_type": "notice of assessment",
        "grantor": "john doe",
        "grantee": "ygrene energy fund inc",
        "is_pace_related": True,
    }
    result = normalize_recorder_document(raw)
    assert result["document_number"] == "2023-0123456"
    assert result["document_type"] == "NOTICE OF ASSESSMENT"
    assert result["grantor"] == "John Doe"
    assert result["grantee"] == "Ygrene Energy Fund Inc"
    assert result["is_pace_related"] is True


def test_normalize_pace_assessment_converts_types():
    from decimal import Decimal
    from datetime import date
    raw = {
        "assessment_amount": "$18,500.00",
        "recording_date": "2022-03-15",
        "term_years": "20",
        "interest_rate": "0.0799",
        "annual_installment": "$1,230.50",
        "improvement_types": "solar, battery_storage",
        "status": "active",
        "source": "recorder",
    }
    result = normalize_pace_assessment(raw)
    assert result["assessment_amount"] == Decimal("18500.00")
    assert result["recording_date"] == date(2022, 3, 15)
    assert result["term_years"] == 20
    assert result["interest_rate"] == Decimal("0.0799")
    assert result["improvement_types"] == ["solar", "battery_storage"]
