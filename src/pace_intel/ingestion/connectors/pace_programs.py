"""
PACE Program public disclosures connector.

Under California law (Cal. Sts. & Hwys. Code §5898.17), PACE administrators
must submit periodic reports to CAEATFA and make program terms publicly available.
Some administrators also publish their own data portals or open datasets.

Known Riverside-active PACE administrators (as of 2024):
  - Ygrene Energy Fund (now part of GreenSky/Goldman Sachs)
  - HERO Program / Renovate America (wound down ~2021, legacy assessments active)
  - CalFirst PACE (Renew Financial)
  - Mosaic (primarily solar)
  - Dividend Finance

This connector aggregates publicly available program-level data including:
  - Program terms (interest rates, max amounts, eligible improvements)
  - Contractor networks (licensed PACE solicitors per program)
  - Geographic coverage within Riverside
"""
import re
from collections.abc import AsyncGenerator
from dataclasses import dataclass, field
from typing import Any

from pace_intel.ingestion.base import BaseConnector

# Known PACE programs with their public disclosure URLs
PACE_PROGRAMS: list[dict[str, Any]] = [
    {
        "name": "Ygrene Energy Fund",
        "program_code": "ygrene",
        "administrator": "Ygrene Energy Fund Inc.",
        "status": "active",
        "disclosure_url": "https://www.ygrene.us/",
        "caeatfa_program_id": "YGRENE",
        "improvements": ["solar", "roofing", "hvac", "windows", "insulation", "ev_charging"],
        "max_loan_pct_of_value": 0.15,
        "typical_rates": {"low": 0.0599, "high": 0.0999},
        "typical_terms": [5, 10, 15, 20, 25],
        "notes": "Acquired by GreenSky/Goldman Sachs; PACE division continues.",
    },
    {
        "name": "HERO Program",
        "program_code": "hero",
        "administrator": "Renovate America Inc.",
        "status": "wind_down",
        "disclosure_url": "https://www.heroprogram.com/",
        "caeatfa_program_id": "HERO",
        "improvements": ["solar", "hvac", "roofing", "windows", "insulation", "water_efficiency"],
        "max_loan_pct_of_value": 0.15,
        "typical_rates": {"low": 0.0699, "high": 0.0999},
        "typical_terms": [5, 10, 15, 20, 25],
        "notes": "Renovate America ceased new originations ~2021. Legacy assessments remain active on tax rolls.",
    },
    {
        "name": "CalFirst PACE",
        "program_code": "calfirst",
        "administrator": "Renew Financial Group LLC",
        "status": "active",
        "disclosure_url": "https://www.renewfinancial.com/",
        "caeatfa_program_id": "CALFIRST",
        "improvements": ["solar", "hvac", "roofing", "water_efficiency", "ev_charging"],
        "max_loan_pct_of_value": 0.15,
        "typical_rates": {"low": 0.0599, "high": 0.0899},
        "typical_terms": [10, 15, 20, 25],
        "notes": "",
    },
    {
        "name": "Mosaic PACE",
        "program_code": "mosaic",
        "administrator": "Solar Mosaic Inc.",
        "status": "active",
        "disclosure_url": "https://www.joinmosaic.com/",
        "caeatfa_program_id": "MOSAIC",
        "improvements": ["solar", "battery_storage", "ev_charging"],
        "max_loan_pct_of_value": 0.15,
        "typical_rates": {"low": 0.0549, "high": 0.0849},
        "typical_terms": [10, 15, 20, 25],
        "notes": "Primarily solar/storage focused.",
    },
]


class PaceProgramsConnector(BaseConnector):
    source_name = "pace_programs"

    async def fetch(self) -> AsyncGenerator[dict[str, Any], None]:
        """Yield known program metadata and attempt to fetch live disclosure pages."""
        for program in PACE_PROGRAMS:
            # Start with our curated static data
            record: dict[str, Any] = {**program, "source": "pace_programs_static", "record_type": "program"}

            # Attempt to enrich from live disclosure page
            try:
                live_data = await self._fetch_program_page(program)
                if live_data:
                    record = {**record, **live_data, "source": "pace_programs_live"}
            except Exception as exc:
                self.log.debug("pace_programs.live_fetch_skipped", program=program["name"], error=str(exc))

            self._write_raw(f"program_{program['program_code']}", record)
            yield record

    async def _fetch_program_page(self, program: dict[str, Any]) -> dict[str, Any] | None:
        """Try to extract current rate/term data from the program's public page."""
        url = program.get("disclosure_url")
        if not url:
            return None

        cache_key = f"program_page_{program['program_code']}"
        cached = self._read_raw(cache_key)
        if cached:
            return cached

        try:
            resp = await self._get_with_retry(url)
        except Exception:
            return None

        from bs4 import BeautifulSoup
        soup = BeautifulSoup(resp.text, "lxml")

        # Extract any rate mentions from the page text
        text = soup.get_text(" ", strip=True)
        rates = re.findall(r"(\d+\.?\d*)\s*%\s*(?:APR|interest|rate)", text, re.IGNORECASE)
        terms = re.findall(r"(\d+)\s*(?:-year|year)", text, re.IGNORECASE)

        result: dict[str, Any] = {}
        if rates:
            float_rates = [float(r) / 100 for r in rates]
            result["live_rate_mentions"] = sorted(set(float_rates))
        if terms:
            result["live_term_mentions"] = sorted({int(t) for t in terms if 3 <= int(t) <= 30})

        if result:
            self._write_raw(cache_key, result)
        return result or None

    async def save(self, record: dict[str, Any]) -> None:
        key = record.get("program_code") or record.get("name") or "unknown"
        self._write_raw(f"pace_program_{key}", record)
