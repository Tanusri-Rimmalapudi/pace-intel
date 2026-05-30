"""
CAEATFA (California Alternative Energy and Advanced Transportation Financing Authority)
PACE program data connector.

CAEATFA is the state authority that approves and oversees PACE program administrators.
They publish:
  1. Quarterly/annual PACE program reports (PDF and sometimes CSV)
  2. A list of approved PACE administrators
  3. Aggregate statewide PACE volume data

Source: https://caeatfa.ca.gov/pace/
Legal basis: Statutory disclosure requirement (Cal. Sts. & Hwys. Code §5898.17).

The CAEATFA data is aggregate (not parcel-level) but is essential for:
  - Identifying active/approved PACE administrators in Riverside
  - Cross-referencing program names with recorder documents
  - Understanding market share by program
"""
import re
from collections.abc import AsyncGenerator
from typing import Any

from bs4 import BeautifulSoup

from pace_intel.ingestion.base import BaseConnector

CAEATFA_PACE_URL = "https://caeatfa.ca.gov/pace/"
CAEATFA_PROGRAM_LIST_URL = "https://caeatfa.ca.gov/pace/program-administrators/"


class CaeatfaConnector(BaseConnector):
    source_name = "caeatfa"

    async def fetch(self) -> AsyncGenerator[dict[str, Any], None]:
        """Fetch the list of approved PACE administrators from CAEATFA."""
        async for record in self._fetch_administrators():
            yield record
        async for record in self._fetch_reports():
            yield record

    async def _fetch_administrators(self) -> AsyncGenerator[dict[str, Any], None]:
        cache_key = "caeatfa_administrators"
        cached = self._read_raw(cache_key)
        if cached:
            for item in cached:
                yield item
            return

        try:
            resp = await self._get_with_retry(CAEATFA_PACE_URL)
        except Exception as exc:
            self.log.error("caeatfa.fetch_failed", error=str(exc))
            return

        soup = BeautifulSoup(resp.text, "lxml")
        records: list[dict[str, Any]] = []

        # CAEATFA lists approved programs in a table or list — parse both
        for table in soup.find_all("table"):
            headers = [th.get_text(strip=True).lower() for th in table.find_all("th")]
            for row in table.find_all("tr")[1:]:
                cells = [td.get_text(strip=True) for td in row.find_all("td")]
                if not cells:
                    continue
                record: dict[str, Any] = {
                    "source": "caeatfa_administrator_list",
                    "record_type": "administrator",
                }
                for i, header in enumerate(headers):
                    if i < len(cells):
                        record[header] = cells[i]
                records.append(record)
                yield record

        # Also parse any bulleted lists of programs
        for ul in soup.find_all("ul"):
            for li in ul.find_all("li"):
                text = li.get_text(strip=True)
                if _looks_like_pace_program(text):
                    link = li.find("a")
                    record = {
                        "name": text,
                        "url": link["href"] if link else None,
                        "source": "caeatfa_administrator_list",
                        "record_type": "administrator",
                    }
                    records.append(record)
                    yield record

        self._write_raw(cache_key, records)
        self.log.info("caeatfa.administrators_fetched", count=len(records))

    async def _fetch_reports(self) -> AsyncGenerator[dict[str, Any], None]:
        """Discover and enumerate downloadable PACE report files."""
        cache_key = "caeatfa_report_links"
        cached = self._read_raw(cache_key)
        if cached:
            for item in cached:
                yield item
            return

        try:
            resp = await self._get_with_retry(CAEATFA_PACE_URL)
        except Exception as exc:
            self.log.error("caeatfa.reports_fetch_failed", error=str(exc))
            return

        soup = BeautifulSoup(resp.text, "lxml")
        reports: list[dict[str, Any]] = []

        for link in soup.find_all("a", href=True):
            href: str = link["href"]
            text = link.get_text(strip=True)
            # Capture PDF/CSV reports (annual/quarterly PACE data)
            if re.search(r"\.(pdf|csv|xlsx?)$", href, re.IGNORECASE) and _is_pace_report(text):
                record = {
                    "url": href if href.startswith("http") else f"https://caeatfa.ca.gov{href}",
                    "title": text,
                    "source": "caeatfa_report",
                    "record_type": "report",
                }
                reports.append(record)
                yield record

        self._write_raw(cache_key, reports)
        self.log.info("caeatfa.reports_discovered", count=len(reports))

    async def save(self, record: dict[str, Any]) -> None:
        key = record.get("name") or record.get("title") or record.get("url") or "unknown"
        self._write_raw(f"caeatfa_{key[:50]}", record)


def _looks_like_pace_program(text: str) -> bool:
    pace_terms = re.compile(
        r"(energy|solar|hvac|pace|financing|ygrene|hero|renovate|calfirst|mosaic)", re.IGNORECASE
    )
    return bool(pace_terms.search(text))


def _is_pace_report(text: str) -> bool:
    return bool(re.search(r"(report|annual|quarterly|data|statistics|volume)", text, re.IGNORECASE))
