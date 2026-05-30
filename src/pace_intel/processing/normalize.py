"""
Normalization: convert raw ingested records into typed model instances.

Rules:
- APNs are always stored as 9-digit strings (digits only, no dashes)
- Monetary values are Decimal
- Dates are datetime.date
- Strings are stripped and title-cased where appropriate
"""
import re
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any


def normalize_apn(raw: str) -> str:
    """Strip all non-digit characters and return a 9-char APN."""
    return re.sub(r"\D", "", raw or "")


def format_apn(apn: str) -> str:
    """Format a 9-digit APN as NNN-NNN-NNN."""
    clean = normalize_apn(apn)
    if len(clean) == 9:
        return f"{clean[:3]}-{clean[3:6]}-{clean[6:]}"
    return apn


def parse_date(raw: Any) -> date | None:
    if raw is None:
        return None
    if isinstance(raw, date):
        return raw
    from dateutil import parser as dateparser
    try:
        return dateparser.parse(str(raw)).date()
    except (ValueError, OverflowError):
        return None


def parse_decimal(raw: Any) -> Decimal | None:
    if raw is None:
        return None
    cleaned = re.sub(r"[^\d.\-]", "", str(raw))
    if not cleaned:
        return None
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None


def parse_int(raw: Any) -> int | None:
    if raw is None:
        return None
    try:
        return int(float(str(raw)))
    except (ValueError, TypeError):
        return None


def title_case(raw: Any) -> str | None:
    if raw is None:
        return None
    return str(raw).strip().title() or None


def normalize_recorder_document(raw: dict[str, Any]) -> dict[str, Any]:
    return {
        "document_number": str(raw.get("document_number", "")).strip(),
        "recording_date": parse_date(raw.get("recording_date")),
        "document_type": str(raw.get("document_type", "")).upper().strip(),
        "document_type_code": raw.get("document_type_code"),
        "grantor": title_case(raw.get("grantor")),
        "grantee": title_case(raw.get("grantee")),
        "book": raw.get("book"),
        "page": raw.get("page"),
        "consideration_amount": parse_decimal(raw.get("consideration_amount")),
        "is_pace_related": bool(raw.get("is_pace_related")),
        "raw_data": raw,
        "source": raw.get("source", "recorder"),
    }


def normalize_assessor_snapshot(raw: dict[str, Any]) -> dict[str, Any]:
    from pace_intel.ingestion.connectors.assessor import AssessorConnector
    return {
        **AssessorConnector.normalize(raw),
        "raw_data": raw,
    }


def normalize_pace_assessment(raw: dict[str, Any]) -> dict[str, Any]:
    improvement_types = raw.get("improvement_types")
    if isinstance(improvement_types, str):
        improvement_types = [t.strip().lower() for t in improvement_types.split(",") if t.strip()]

    return {
        "document_number": raw.get("document_number"),
        "assessment_amount": parse_decimal(raw.get("assessment_amount")),
        "recording_date": parse_date(raw.get("recording_date")),
        "term_years": parse_int(raw.get("term_years")),
        "interest_rate": parse_decimal(raw.get("interest_rate")),
        "annual_installment": parse_decimal(raw.get("annual_installment")),
        "improvement_types": improvement_types,
        "improvement_description": raw.get("improvement_description"),
        "contractor_name": title_case(raw.get("contractor_name")),
        "contractor_license": raw.get("contractor_license"),
        "status": raw.get("status", "active"),
        "source": raw.get("source", "recorder"),
        "raw_data": raw,
    }


def normalize_tax_record(raw: dict[str, Any]) -> dict[str, Any]:
    from pace_intel.ingestion.connectors.tax_roll import TaxRollConnector
    return {
        **TaxRollConnector.normalize(raw),
        "raw_data": raw,
    }
