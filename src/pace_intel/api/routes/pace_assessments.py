from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from pace_intel.storage.database import get_session
from pace_intel.storage import repository as repo

router = APIRouter()

SessionDep = Annotated[AsyncSession, Depends(get_session)]


@router.get("/")
async def list_assessments(
    session: SessionDep,
    zip_code: str | None = Query(default=None, description="Filter by ZIP code"),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> list[dict[str, Any]]:
    """List active PACE assessments with optional ZIP filter."""
    assessments = await repo.get_active_pace_assessments(
        session, zip_code=zip_code, limit=limit, offset=offset
    )
    return [
        {
            "id": str(a.id),
            "parcel_id": str(a.parcel_id),
            "document_number": a.document_number,
            "assessment_amount": float(a.assessment_amount) if a.assessment_amount else None,
            "recording_date": str(a.recording_date) if a.recording_date else None,
            "term_years": a.term_years,
            "interest_rate": float(a.interest_rate) if a.interest_rate else None,
            "annual_installment": float(a.annual_installment) if a.annual_installment else None,
            "improvement_types": a.improvement_types,
            "status": a.status,
            "source": a.source,
        }
        for a in assessments
    ]
