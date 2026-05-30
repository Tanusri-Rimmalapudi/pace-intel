"""
Entity linker: connect recorder documents, assessor snapshots, and tax records
to the canonical Parcel entity via APN.

Also links PACE assessments to PaceAdministrator records using fuzzy name matching.
"""
import re
from difflib import SequenceMatcher
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from pace_intel.observability.logging import get_logger
from pace_intel.storage import repository as repo
from pace_intel.storage.models import PaceAdministrator, Parcel

log = get_logger(__name__)

# PACE program name aliases for fuzzy matching
_PROGRAM_ALIASES: dict[str, str] = {
    "ygrene": "Ygrene Energy Fund",
    "hero": "HERO Program",
    "renovate america": "HERO Program",
    "calfirst": "CalFirst PACE",
    "renew financial": "CalFirst PACE",
    "mosaic": "Mosaic PACE",
    "solar mosaic": "Mosaic PACE",
    "dividend": "Dividend Finance",
}


async def get_or_create_parcel(session: AsyncSession, apn: str, **kwargs: Any) -> Parcel:
    """Return the canonical Parcel for this APN, creating it if needed."""
    from pace_intel.processing.normalize import format_apn, normalize_apn
    clean_apn = normalize_apn(apn)
    if not clean_apn:
        raise ValueError(f"Cannot link record with empty APN: {apn!r}")
    return await repo.upsert_parcel(session, clean_apn, apn_formatted=format_apn(clean_apn), **kwargs)


async def resolve_administrator(
    session: AsyncSession,
    program_name: str,
) -> PaceAdministrator | None:
    """
    Match a raw program name string to a canonical PaceAdministrator record.
    Uses alias lookup first, then fuzzy matching as fallback.
    """
    from sqlalchemy import select
    normalized = program_name.lower().strip()

    # Direct alias match
    canonical = _PROGRAM_ALIASES.get(normalized)
    if not canonical:
        for alias, canon in _PROGRAM_ALIASES.items():
            if alias in normalized:
                canonical = canon
                break

    if canonical:
        result = await session.execute(
            select(PaceAdministrator).where(PaceAdministrator.name == canonical)
        )
        admin = result.scalar_one_or_none()
        if admin:
            return admin

    # Fuzzy fallback against all known administrators
    result = await session.execute(select(PaceAdministrator))
    admins = result.scalars().all()
    best: PaceAdministrator | None = None
    best_score = 0.0
    for admin in admins:
        score = SequenceMatcher(None, normalized, admin.name.lower()).ratio()
        if score > best_score:
            best_score = score
            best = admin

    if best and best_score > 0.6:
        log.debug("linker.fuzzy_match", raw_name=program_name, matched=best.name, score=round(best_score, 3))
        return best

    log.warning("linker.unresolved_administrator", raw_name=program_name)
    return None


def extract_apn_from_document(raw: dict[str, Any]) -> str | None:
    """Try to extract an APN from a recorder document's raw data."""
    for field in ("apn", "ain", "parcel_number", "assessor_parcel_number"):
        val = raw.get(field)
        if val:
            from pace_intel.processing.normalize import normalize_apn
            clean = normalize_apn(str(val))
            if len(clean) == 9:
                return clean
    return None


def extract_pace_program_from_grantee(grantee: str | None) -> str | None:
    """Identify a PACE administrator from a recorder document grantee name."""
    if not grantee:
        return None
    lower = grantee.lower()
    for alias in _PROGRAM_ALIASES:
        if alias in lower:
            return _PROGRAM_ALIASES[alias]
    return None
