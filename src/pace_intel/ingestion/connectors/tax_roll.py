"""
Riverside County Secured Tax Roll connector.

The Riverside County Treasurer-Tax Collector publishes the secured tax roll
annually. PACE assessments appear as special assessment line items on the
property tax bill (Cal. Sts. & Hwys. Code §5898.24).

Access strategies:
  1. Treasurer open data portal at countytreasurer.org (if published as CSV/Excel)
  2. CPRA request to the Tax Collector for the full secured roll CSV
  3. Individual parcel lookups at tax.rctlma.org

This connector handles options 1 and 3. For option 2, use load_from_csv().

PACE-specific fields on the tax roll:
  - Special assessment line with program name (e.g., "YGRENE ENERGY FUND")
  - Annual installment amount
  - Assessment balance
"""
from collections.abc import AsyncGenerator
from typing import Any
from urllib.parse import urlencode

from bs4 import BeautifulSoup

from pace_intel.ingestion.base import BaseConnector

TAX_PARCEL_LOOKUP_URL = "https://tax.rctlma.org/propertytax/TaxPayerSearch"
TREASURER_DATA_URL = "https://data.rctlma.org/resource"

# Known Socrata dataset IDs (verify at data.rctlma.org)
TAX_ROLL_DATASET_ID = "tax-roll-placeholder"  # Replace with actual dataset ID

PACE_TAX_KEYWORDS = frozenset([
    "YGRENE", "HERO", "CALFIRST", "RENOVATE AMERICA", "RENEW FINANCIAL",
    "PACE", "PROPERTY ASSESSED", "CLEAN ENERGY", "MOSAIC",
])


class TaxRollConnector(BaseConnector):
    source_name = "tax_roll"

    def __init__(self, tax_year: int | None = None, apn_list: list[str] | None = None) -> None:
        super().__init__()
        from datetime import date
        self.tax_year = tax_year or date.today().year
        self.apn_list = apn_list  # None = full roll, list = targeted lookups

    async def fetch(self) -> AsyncGenerator[dict[str, Any], None]:
        if self.apn_list:
            async for record in self._fetch_by_apn_list(self.apn_list):
                yield record
        else:
            async for record in self._fetch_open_data():
                yield record

    async def _fetch_open_data(self) -> AsyncGenerator[dict[str, Any], None]:
        """Attempt Socrata open data fetch for the full tax roll."""
        url = f"{TREASURER_DATA_URL}/{TAX_ROLL_DATASET_ID}.json"
        offset = 0
        page_size = 1000

        while True:
            params = {
                "$limit": page_size,
                "$offset": offset,
                "$where": f"fiscal_year={self.tax_year}",
                "$order": "apn ASC",
            }
            cache_key = f"taxroll_{self.tax_year}_offset{offset}"
            cached = self._read_raw(cache_key)
            if cached is not None:
                for r in cached:
                    if _has_pace_assessment(r):
                        yield {**r, "source": "tax_roll_socrata"}
                if len(cached) < page_size:
                    break
                offset += page_size
                continue

            try:
                resp = await self._get_with_retry(f"{url}?{urlencode(params)}")
                records: list[dict[str, Any]] = resp.json()
            except Exception as exc:
                self.log.warning("tax_roll.open_data_unavailable", error=str(exc))
                self.log.info("tax_roll.suggest_cpra", note="File a CPRA request for the secured tax roll CSV")
                return

            self._write_raw(cache_key, records)
            for r in records:
                if _has_pace_assessment(r):
                    yield {**r, "source": "tax_roll_socrata"}

            if len(records) < page_size:
                break
            offset += page_size

    async def _fetch_by_apn_list(self, apns: list[str]) -> AsyncGenerator[dict[str, Any], None]:
        """Individual parcel lookups for a targeted list of APNs."""
        for apn in apns:
            cache_key = f"taxroll_parcel_{apn}_{self.tax_year}"
            cached = self._read_raw(cache_key)
            if cached:
                yield cached
                continue

            try:
                record = await self._scrape_parcel_tax(apn)
                if record:
                    self._write_raw(cache_key, record)
                    yield record
            except Exception as exc:
                self.log.warning("tax_roll.parcel_lookup_failed", apn=apn, error=str(exc))

    async def _scrape_parcel_tax(self, apn: str) -> dict[str, Any] | None:
        """Scrape individual parcel tax detail from the Treasurer portal."""
        params = {"APN": apn, "TaxYear": self.tax_year}
        resp = await self._get_with_retry(f"{TAX_PARCEL_LOOKUP_URL}?{urlencode(params)}")
        soup = BeautifulSoup(resp.text, "lxml")

        result: dict[str, Any] = {"apn": apn, "tax_year": self.tax_year, "source": "tax_roll_portal"}
        pace_items: list[dict[str, Any]] = []

        for row in soup.find_all("tr"):
            cells = [td.get_text(strip=True) for td in row.find_all("td")]
            if len(cells) >= 2:
                label, value = cells[0].upper(), cells[1]
                if any(kw in label for kw in PACE_TAX_KEYWORDS):
                    pace_items.append({"description": cells[0], "amount": value})
                elif "TOTAL" in label and "TAX" in label:
                    result["total_tax_amount"] = value
                elif "LAND" in label:
                    result["ad_valorem_tax"] = value

        if pace_items:
            result["pace_line_items"] = pace_items
            result["has_pace"] = True
        else:
            result["has_pace"] = False

        return result

    async def save(self, record: dict[str, Any]) -> None:
        apn = record.get("apn", "unknown")
        self._write_raw(f"tax_{apn}_{self.tax_year}", record)

    @staticmethod
    async def load_from_csv(csv_path: str) -> AsyncGenerator[dict[str, Any], None]:
        """Load from a CPRA-provided tax roll CSV export."""
        import csv
        import aiofiles

        async with aiofiles.open(csv_path, encoding="utf-8") as f:
            content = await f.read()

        reader = csv.DictReader(content.splitlines())
        for row in reader:
            if _has_pace_assessment(row):
                yield {**row, "source": "tax_roll_cpra_export"}

    @staticmethod
    def normalize(raw: dict[str, Any]) -> dict[str, Any]:
        """Map raw tax roll fields to TaxRecord schema."""
        from pace_intel.ingestion.connectors.assessor import _decimal, _int
        return {
            "apn": raw.get("apn") or raw.get("ain") or "",
            "tax_year": _int(raw.get("tax_year") or raw.get("fiscal_year")),
            "total_tax_amount": _decimal(raw.get("total_tax_amount")),
            "ad_valorem_tax": _decimal(raw.get("ad_valorem_tax")),
            "pace_installment_amount": _decimal(raw.get("pace_installment_amount")),
            "pace_program_name": raw.get("pace_program_name") or _extract_pace_program(raw),
            "delinquent": str(raw.get("delinquent", "")).upper() in ("Y", "YES", "1", "TRUE"),
        }


def _has_pace_assessment(record: dict[str, Any]) -> bool:
    combined = " ".join(str(v).upper() for v in record.values())
    return any(kw in combined for kw in PACE_TAX_KEYWORDS)


def _extract_pace_program(raw: dict[str, Any]) -> str | None:
    for v in raw.values():
        text = str(v).upper()
        for kw in PACE_TAX_KEYWORDS:
            if kw in text:
                return text.title()
    return None
