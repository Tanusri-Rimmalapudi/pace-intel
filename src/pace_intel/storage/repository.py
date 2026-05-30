"""
Data-access layer — all DB queries go through here, never in route handlers.
"""
from datetime import date
from decimal import Decimal
from typing import Optional
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from pace_intel.storage.models import (
    AssessorSnapshot,
    IngestRun,
    PaceAdministrator,
    PaceAssessment,
    Parcel,
    RecorderDocument,
    TaxRecord,
)


# ---------------------------------------------------------------------------
# Parcel
# ---------------------------------------------------------------------------

async def get_parcel_by_apn(session: AsyncSession, apn: str) -> Optional[Parcel]:
    result = await session.execute(select(Parcel).where(Parcel.apn == apn))
    return result.scalar_one_or_none()


async def upsert_parcel(session: AsyncSession, apn: str, **kwargs: object) -> Parcel:
    parcel = await get_parcel_by_apn(session, apn)
    if parcel is None:
        parcel = Parcel(apn=apn, apn_formatted=_format_apn(apn), **kwargs)  # type: ignore[arg-type]
        session.add(parcel)
    else:
        for k, v in kwargs.items():
            setattr(parcel, k, v)
    await session.flush()
    return parcel


def _format_apn(apn: str) -> str:
    digits = apn.replace("-", "").replace(" ", "")
    if len(digits) == 9:
        return f"{digits[:3]}-{digits[3:6]}-{digits[6:]}"
    return apn


# ---------------------------------------------------------------------------
# PACE assessments
# ---------------------------------------------------------------------------

async def get_active_pace_assessments(
    session: AsyncSession,
    *,
    zip_code: Optional[str] = None,
    administrator_id: Optional[UUID] = None,
    limit: int = 100,
    offset: int = 0,
) -> list[PaceAssessment]:
    q = (
        select(PaceAssessment)
        .join(Parcel)
        .where(PaceAssessment.status == "active")
    )
    if zip_code:
        q = q.where(Parcel.situs_zip == zip_code)
    if administrator_id:
        q = q.where(PaceAssessment.administrator_id == administrator_id)
    q = q.order_by(PaceAssessment.recording_date.desc()).limit(limit).offset(offset)
    result = await session.execute(q)
    return list(result.scalars().all())


async def count_pace_by_zip(session: AsyncSession) -> list[dict]:
    q = (
        select(
            Parcel.situs_zip,
            func.count(PaceAssessment.id).label("assessment_count"),
            func.sum(PaceAssessment.assessment_amount).label("total_amount"),
        )
        .join(PaceAssessment, PaceAssessment.parcel_id == Parcel.id)
        .where(PaceAssessment.status == "active")
        .group_by(Parcel.situs_zip)
        .order_by(func.count(PaceAssessment.id).desc())
    )
    result = await session.execute(q)
    return [{"zip_code": r.situs_zip, "count": r.assessment_count, "total_amount": r.total_amount} for r in result]


async def count_pace_by_program(session: AsyncSession) -> list[dict]:
    q = (
        select(
            PaceAdministrator.name,
            func.count(PaceAssessment.id).label("count"),
            func.sum(PaceAssessment.assessment_amount).label("total_amount"),
            func.avg(PaceAssessment.assessment_amount).label("avg_amount"),
        )
        .join(PaceAssessment, PaceAssessment.administrator_id == PaceAdministrator.id)
        .where(PaceAssessment.status == "active")
        .group_by(PaceAdministrator.name)
        .order_by(func.count(PaceAssessment.id).desc())
    )
    result = await session.execute(q)
    return [
        {
            "program": r.name,
            "count": r.count,
            "total_amount": r.total_amount,
            "avg_amount": r.avg_amount,
        }
        for r in result
    ]


async def pace_adoption_trend(
    session: AsyncSession,
    start_year: int = 2014,
) -> list[dict]:
    """Monthly adoption trend — new assessments recorded per month."""
    q = (
        select(
            func.date_trunc("month", PaceAssessment.recording_date).label("month"),
            func.count(PaceAssessment.id).label("new_assessments"),
            func.sum(PaceAssessment.assessment_amount).label("total_amount"),
        )
        .where(func.extract("year", PaceAssessment.recording_date) >= start_year)
        .group_by(func.date_trunc("month", PaceAssessment.recording_date))
        .order_by(func.date_trunc("month", PaceAssessment.recording_date))
    )
    result = await session.execute(q)
    return [{"month": str(r.month), "new_assessments": r.new_assessments, "total_amount": r.total_amount} for r in result]


# ---------------------------------------------------------------------------
# Ingest run log
# ---------------------------------------------------------------------------

async def create_ingest_run(session: AsyncSession, source: str, started_at: date) -> IngestRun:
    from datetime import datetime
    run = IngestRun(source=source, started_at=datetime.fromisoformat(str(started_at)))
    session.add(run)
    await session.flush()
    return run


async def finish_ingest_run(
    session: AsyncSession,
    run_id: UUID,
    *,
    status: str,
    records_fetched: int = 0,
    records_inserted: int = 0,
    records_updated: int = 0,
    error_message: Optional[str] = None,
) -> None:
    from datetime import datetime, timezone
    await session.execute(
        update(IngestRun)
        .where(IngestRun.id == run_id)
        .values(
            status=status,
            finished_at=datetime.now(timezone.utc),
            records_fetched=records_fetched,
            records_inserted=records_inserted,
            records_updated=records_updated,
            error_message=error_message,
        )
    )
