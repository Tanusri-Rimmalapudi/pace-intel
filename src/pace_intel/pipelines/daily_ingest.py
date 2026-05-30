"""
Daily ingestion pipeline — orchestrated with Prefect.

Run manually:  python -m pace_intel.pipelines.daily_ingest
Run via Make:  make ingest-all
Schedule:      Prefect deployment (see scripts/deploy_flows.py)
"""
import asyncio
from datetime import date, datetime, timezone
from typing import Any

from prefect import flow, task
from prefect.logging import get_run_logger

from pace_intel.ingestion.connectors.assessor import AssessorConnector
from pace_intel.ingestion.connectors.caeatfa import CaeatfaConnector
from pace_intel.ingestion.connectors.county_recorder import CountyRecorderConnector
from pace_intel.ingestion.connectors.dfpi import DfpiConnector
from pace_intel.ingestion.connectors.pace_programs import PaceProgramsConnector
from pace_intel.ingestion.connectors.tax_roll import TaxRollConnector
from pace_intel.observability.metrics import data_last_updated_timestamp
from pace_intel.storage.database import AsyncSessionLocal
from pace_intel.storage.models import IngestRun, PaceAdministrator


# ---------------------------------------------------------------------------
# Individual source tasks
# ---------------------------------------------------------------------------

@task(name="ingest-recorder", retries=2, retry_delay_seconds=60)
async def ingest_recorder(start_date: date, end_date: date) -> dict[str, Any]:
    logger = get_run_logger()
    connector = CountyRecorderConnector(start_date=start_date, end_date=end_date)
    counts = await connector.run()
    logger.info(f"Recorder ingest complete: {counts}")
    data_last_updated_timestamp.labels(source="recorder").set(datetime.now(timezone.utc).timestamp())
    return counts


@task(name="ingest-assessor", retries=2, retry_delay_seconds=120)
async def ingest_assessor(tax_year: int | None = None) -> dict[str, Any]:
    logger = get_run_logger()
    connector = AssessorConnector(tax_year=tax_year)
    counts = await connector.run()

    # Write normalized records to DB
    async with AsyncSessionLocal() as session:
        await _load_assessor_to_db(session, connector, tax_year or date.today().year)

    logger.info(f"Assessor ingest complete: {counts}")
    data_last_updated_timestamp.labels(source="assessor").set(datetime.now(timezone.utc).timestamp())
    return counts


@task(name="ingest-caeatfa", retries=2, retry_delay_seconds=60)
async def ingest_caeatfa() -> dict[str, Any]:
    logger = get_run_logger()
    connector = CaeatfaConnector()
    counts = await connector.run()

    async with AsyncSessionLocal() as session:
        await _load_administrators_to_db(session, connector)

    logger.info(f"CAEATFA ingest complete: {counts}")
    data_last_updated_timestamp.labels(source="caeatfa").set(datetime.now(timezone.utc).timestamp())
    return counts


@task(name="ingest-dfpi", retries=2, retry_delay_seconds=60)
async def ingest_dfpi() -> dict[str, Any]:
    logger = get_run_logger()
    connector = DfpiConnector()
    counts = await connector.run()
    logger.info(f"DFPI ingest complete: {counts}")
    data_last_updated_timestamp.labels(source="dfpi").set(datetime.now(timezone.utc).timestamp())
    return counts


@task(name="ingest-pace-programs", retries=1, retry_delay_seconds=30)
async def ingest_pace_programs() -> dict[str, Any]:
    logger = get_run_logger()
    connector = PaceProgramsConnector()
    counts = await connector.run()

    async with AsyncSessionLocal() as session:
        await _seed_pace_administrators(session)

    logger.info(f"PACE programs ingest complete: {counts}")
    data_last_updated_timestamp.labels(source="pace_programs").set(datetime.now(timezone.utc).timestamp())
    return counts


# ---------------------------------------------------------------------------
# Main flow
# ---------------------------------------------------------------------------

@flow(name="daily-pace-ingest", log_prints=True)
async def daily_ingest_flow(
    ingest_date: date | None = None,
    sources: list[str] | None = None,
) -> dict[str, Any]:
    """
    Main daily ingestion flow. Runs all sources unless a subset is specified.
    Safe to re-run — each connector caches raw responses.
    """
    run_date = ingest_date or date.today()
    active_sources = set(sources or ["recorder", "assessor", "caeatfa", "dfpi", "pace_programs"])
    results: dict[str, Any] = {}

    # PACE programs and administrators first (required for FK linking)
    if "pace_programs" in active_sources:
        results["pace_programs"] = await ingest_pace_programs()
    if "caeatfa" in active_sources:
        results["caeatfa"] = await ingest_caeatfa()
    if "dfpi" in active_sources:
        results["dfpi"] = await ingest_dfpi()

    # Then property-level sources
    if "assessor" in active_sources:
        results["assessor"] = await ingest_assessor()
    if "recorder" in active_sources:
        from datetime import timedelta
        results["recorder"] = await ingest_recorder(
            start_date=run_date - timedelta(days=1),
            end_date=run_date,
        )

    return results


# ---------------------------------------------------------------------------
# DB load helpers
# ---------------------------------------------------------------------------

async def _seed_pace_administrators(session: Any) -> None:
    """Insert known PACE administrators from static config if not already present."""
    from pace_intel.ingestion.connectors.pace_programs import PACE_PROGRAMS
    from sqlalchemy import select

    for prog in PACE_PROGRAMS:
        existing = await session.execute(
            select(PaceAdministrator).where(PaceAdministrator.name == prog["name"])
        )
        if existing.scalar_one_or_none() is None:
            admin = PaceAdministrator(
                name=prog["name"],
                program_name=prog["name"],
                caeatfa_program_id=prog.get("caeatfa_program_id"),
                website=prog.get("disclosure_url"),
                status=prog.get("status", "active"),
            )
            session.add(admin)

    await session.commit()


async def _load_assessor_to_db(session: Any, connector: AssessorConnector, tax_year: int) -> None:
    """Read cached assessor pages and upsert into DB."""
    from pace_intel.processing.linker import get_or_create_parcel
    from pace_intel.processing.normalize import normalize_assessor_snapshot
    from pace_intel.storage.models import AssessorSnapshot
    from sqlalchemy import select

    offset = 0
    page_size = 1000
    while True:
        cache_key = f"assessor_riverside_{tax_year}_offset{offset}"
        records = connector._read_raw(cache_key)
        if records is None:
            break
        for raw in records:
            normalized = normalize_assessor_snapshot(raw)
            apn = normalized.get("apn")
            if not apn:
                continue
            parcel = await get_or_create_parcel(
                session,
                apn,
                situs_address=normalized.get("situs_address"),
                situs_city=normalized.get("situs_city", "Riverside"),
                situs_state="CA",
                situs_zip=normalized.get("situs_zip"),
            )

            existing = await session.execute(
                select(AssessorSnapshot)
                .where(AssessorSnapshot.parcel_id == parcel.id)
                .where(AssessorSnapshot.snapshot_year == tax_year)
            )
            snap = existing.scalar_one_or_none()
            if snap is None:
                snap = AssessorSnapshot(parcel_id=parcel.id, snapshot_year=tax_year)
                session.add(snap)
            for k, v in normalized.items():
                if k not in ("apn",) and hasattr(snap, k):
                    setattr(snap, k, v)

        await session.commit()
        if len(records) < page_size:
            break
        offset += page_size


async def _load_administrators_to_db(session: Any, connector: CaeatfaConnector) -> None:
    """Upsert CAEATFA-discovered administrators."""
    # CAEATFA data is mostly aggregate — merge into existing admin records
    cached = connector._read_raw("caeatfa_administrators")
    if not cached:
        return
    from sqlalchemy import select
    for record in cached:
        name = record.get("name") or record.get("administrator") or record.get("program_name")
        if not name:
            continue
        existing = await session.execute(
            select(PaceAdministrator).where(PaceAdministrator.name == name)
        )
        if existing.scalar_one_or_none() is None:
            session.add(PaceAdministrator(name=name, raw_data=record))
    await session.commit()


# ---------------------------------------------------------------------------
# CLI entrypoint
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Run PACE ingest pipeline")
    parser.add_argument("--source", nargs="+", help="Sources to ingest (default: all)")
    parser.add_argument("--date", type=date.fromisoformat, help="Run date (default: today)")
    args = parser.parse_args()

    asyncio.run(daily_ingest_flow(ingest_date=args.date, sources=args.source))
