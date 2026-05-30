from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from pace_intel.storage.database import get_session
from pace_intel.storage import repository as repo

router = APIRouter()

SessionDep = Annotated[AsyncSession, Depends(get_session)]


@router.get("/{apn}")
async def get_property(apn: str, session: SessionDep) -> dict[str, Any]:
    """
    Look up a property by APN (Assessor's Parcel Number).
    Returns assessor characteristics, PACE assessments, and tax records.
    Accepts APN in any format (with or without dashes).
    """
    from pace_intel.processing.normalize import normalize_apn
    clean_apn = normalize_apn(apn)
    parcel = await repo.get_parcel_by_apn(session, clean_apn)
    if parcel is None:
        raise HTTPException(status_code=404, detail=f"Parcel {apn} not found")

    return {
        "apn": parcel.apn_formatted,
        "address": parcel.situs_address,
        "city": parcel.situs_city,
        "zip": parcel.situs_zip,
        "pace_assessments": [
            {
                "amount": float(a.assessment_amount) if a.assessment_amount else None,
                "date": str(a.recording_date) if a.recording_date else None,
                "status": a.status,
                "term_years": a.term_years,
                "interest_rate": float(a.interest_rate) if a.interest_rate else None,
                "improvement_types": a.improvement_types,
            }
            for a in parcel.pace_assessments
        ],
        "assessor": [
            {
                "year": s.snapshot_year,
                "year_built": s.year_built,
                "building_sqft": s.building_sqft,
                "bedrooms": s.bedrooms,
                "assessed_total_value": float(s.assessed_total_value) if s.assessed_total_value else None,
            }
            for s in parcel.assessor_snapshots
        ],
    }
