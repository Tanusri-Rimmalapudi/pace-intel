from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from pace_intel.storage.database import get_session
from pace_intel.storage import repository as repo

router = APIRouter()

SessionDep = Annotated[AsyncSession, Depends(get_session)]


@router.get("/adoption-trend")
async def adoption_trend(
    session: SessionDep,
    start_year: int = Query(default=2015, ge=2005, le=2030),
) -> list[dict[str, Any]]:
    """Monthly PACE adoption trend — new assessments and total dollar volume."""
    return await repo.pace_adoption_trend(session, start_year=start_year)


@router.get("/by-zip")
async def by_zip(session: SessionDep) -> list[dict[str, Any]]:
    """PACE assessment counts and total dollar volume by ZIP code."""
    return await repo.count_pace_by_zip(session)


@router.get("/by-program")
async def by_program(session: SessionDep) -> list[dict[str, Any]]:
    """PACE assessment counts, total volume, and average amount by administrator."""
    return await repo.count_pace_by_program(session)
