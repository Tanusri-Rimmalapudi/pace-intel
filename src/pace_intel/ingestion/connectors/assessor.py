"""
Riverside County Assessor connector.

Primary source: Riverside County Open Data portal (data.rctlma.org)
which publishes the Assessor parcel roll as a Socrata dataset.

Dataset: "Assessor Parcel Characteristics" — updated annually.
API endpoint uses the Socrata Open Data API (SODA).

Fallback: GIS/ArcGIS REST service at gis.rivco.org for individual parcel lookups.

Legal basis: California Public Records Act (Gov. Code §6250).
Restriction: Owner name/address may not be used for commercial solicitation
             (Cal. Rev. & Tax. Code §408.2).
"""
from collections.abc import AsyncGenerator
from typing import Any
from urllib.parse import urlencode

from pace_intel.config import settings
from pace_intel.ingestion.base import BaseConnector

# Riverside County / RCTC open data (Socrata-based)
SOCRATA_BASE = "https://data.rctlma.org/resource"
ASSESSOR_DATASET_ID = "qvn9-smj2"  # Verify current dataset ID at data.rctlma.org
PAGE_SIZE = 1000


class AssessorConnector(BaseConnector):
    source_name = "assessor"

    def __init__(self, tax_year: int | None = None) -> None:
        super().__init__()
        from datetime import date
        self.tax_year = tax_year or date.today().year

    async def fetch(self) -> AsyncGenerator[dict[str, Any], None]:
        """
        Page through the Socrata SODA API for all Riverside City parcels.
        Filters to situs_city = 'RIVERSIDE' to scope to the target area.
        """
        offset = 0
        url = f"{SOCRATA_BASE}/{ASSESSOR_DATASET_ID}.json"
        headers = {}
        if settings.riverside_socrata_token:
            headers["X-App-Token"] = settings.riverside_socrata_token

        while True:
            params: dict[str, Any] = {
                "$limit": PAGE_SIZE,
                "$offset": offset,
                "$where": "situs_city='RIVERSIDE'",
                "$order": "apn ASC",
            }
            cache_key = f"assessor_riverside_{self.tax_year}_offset{offset}"
            cached = self._read_raw(cache_key)
            if cached is not None:
                for record in cached:
                    yield {**record, "tax_year": self.tax_year, "source": "assessor_socrata"}
                if len(cached) < PAGE_SIZE:
                    break
                offset += PAGE_SIZE
                continue

            try:
                resp = await self._get_with_retry(f"{url}?{urlencode(params)}", headers=headers)
                records: list[dict[str, Any]] = resp.json()
            except Exception as exc:
                self.log.error("assessor.fetch_failed", offset=offset, error=str(exc))
                raise

            self._write_raw(cache_key, records)

            for record in records:
                yield {**record, "tax_year": self.tax_year, "source": "assessor_socrata"}

            if len(records) < PAGE_SIZE:
                break
            offset += PAGE_SIZE

        self.log.info("assessor.fetch_complete", tax_year=self.tax_year, last_offset=offset)

    async def save(self, record: dict[str, Any]) -> None:
        """Raw records are already cached per-page in fetch(). DB write handled by pipeline."""
        pass

    @staticmethod
    def normalize(raw: dict[str, Any]) -> dict[str, Any]:
        """Map Socrata field names to our internal schema."""
        return {
            "apn": _clean_apn(raw.get("apn") or raw.get("ain") or ""),
            "situs_address": raw.get("situs_street_address") or raw.get("situs_address"),
            "situs_city": raw.get("situs_city", "RIVERSIDE").title(),
            "situs_state": "CA",
            "situs_zip": raw.get("situs_zip5") or raw.get("situs_zip"),
            "owner_name": raw.get("owner_name"),
            "property_use_code": raw.get("property_use_code") or raw.get("use_code"),
            "property_use_description": raw.get("property_use_desc"),
            "year_built": _int(raw.get("year_built")),
            "effective_year_built": _int(raw.get("effective_year_built")),
            "building_sqft": _int(raw.get("building_sqft") or raw.get("sqft_living_area")),
            "lot_sqft": _int(raw.get("lot_sqft") or raw.get("lot_area")),
            "bedrooms": _int(raw.get("bedrooms")),
            "bathrooms": raw.get("bathrooms"),
            "stories": _int(raw.get("stories")),
            "pool": raw.get("pool", "").upper() in ("Y", "YES", "1"),
            "assessed_land_value": _decimal(raw.get("assessed_land_value")),
            "assessed_improvement_value": _decimal(raw.get("assessed_improvement_value")),
            "assessed_total_value": _decimal(raw.get("assessed_total_value") or raw.get("net_assessed_value")),
            "homeowners_exemption": raw.get("homeowners_exemption", "").upper() in ("Y", "YES", "1"),
        }


def _clean_apn(apn: str) -> str:
    return apn.replace("-", "").replace(" ", "").replace(".", "")


def _int(v: Any) -> int | None:
    if v is None:
        return None
    try:
        return int(float(str(v)))
    except (ValueError, TypeError):
        return None


def _decimal(v: Any) -> Any:
    if v is None:
        return None
    from decimal import Decimal, InvalidOperation
    try:
        return Decimal(str(v).replace(",", ""))
    except InvalidOperation:
        return None
