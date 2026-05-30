"""
Riverside County Recorder-Clerk connector.

Strategy: The recorder's public portal (www.riversideca.gov/recorder/) supports
individual document lookups. Bulk access to PACE-relevant document types
(Notice of Assessment, Release of Lien) requires either:
  1. A formal CPRA request for a bulk data export (preferred for large backfills), or
  2. Scraping the document-type search filtered to PACE keywords.

This connector implements option 2 for incremental updates and raises a
CpraRequestRequired error when a bulk backfill is detected, prompting the
operator to file a formal request.

Document types to capture:
  - "NOTICE OF ASSESSMENT" (PACE lien creation)
  - "RELEASE OF ASSESSMENT" / "RELEASE OF LIEN" (payoff)
  - "PACE" keyword in grantee/grantor
"""
import re
from collections.abc import AsyncGenerator
from datetime import date, timedelta
from typing import Any

from bs4 import BeautifulSoup

from pace_intel.ingestion.base import BaseConnector
from pace_intel.observability.logging import get_logger

log = get_logger(__name__)

RECORDER_SEARCH_URL = "https://www.riversideca.gov/recorder/SearchResults.aspx"

PACE_DOC_TYPES = frozenset([
    "NOTICE OF ASSESSMENT",
    "NOTICE OF PROPERTY ASSESSED CLEAN ENERGY",
    "PROPERTY ASSESSED CLEAN ENERGY",
    "RELEASE OF ASSESSMENT",
    "PACE AGREEMENT",
])

PACE_GRANTEE_KEYWORDS = re.compile(
    r"(ygrene|hero\b|calfirst|cal first|renovate america|renew financial|mosaic|greensky|pace)",
    re.IGNORECASE,
)


class CpraRequestRequired(Exception):
    """Raised when the requested date range is too large for portal scraping."""


class CountyRecorderConnector(BaseConnector):
    source_name = "recorder"

    def __init__(
        self,
        start_date: date | None = None,
        end_date: date | None = None,
        max_days_per_run: int = 30,
    ) -> None:
        super().__init__()
        self.end_date = end_date or date.today()
        self.start_date = start_date or (self.end_date - timedelta(days=7))

        span = (self.end_date - self.start_date).days
        if span > max_days_per_run:
            raise CpraRequestRequired(
                f"Requested {span}-day range exceeds {max_days_per_run}-day portal limit. "
                "File a California Public Records Act (Gov. Code §6250) request to "
                "recorder@rivco.org for a bulk data export of PACE-related documents."
            )

    async def fetch(self) -> AsyncGenerator[dict[str, Any], None]:
        """
        Scrape the recorder's document-search portal for PACE-related documents.
        Yields one dict per document found.

        NOTE: The recorder portal is session-based. If scraping is blocked,
        fall back to the CSV export from a CPRA request and use load_from_csv().
        """
        current = self.start_date
        while current <= self.end_date:
            self.log.info("recorder.scrape_day", date=str(current))
            cache_key = f"recorder_{current.isoformat()}"
            cached = self._read_raw(cache_key)
            if cached:
                for doc in cached:
                    yield doc
                current += timedelta(days=1)
                continue

            day_records: list[dict[str, Any]] = []
            try:
                docs = await self._scrape_day(current)
                for doc in docs:
                    day_records.append(doc)
                    yield doc
                self._write_raw(cache_key, day_records)
            except Exception as exc:
                self.log.warning("recorder.scrape_failed", date=str(current), error=str(exc))

            current += timedelta(days=1)

    async def _scrape_day(self, day: date) -> list[dict[str, Any]]:
        """Scrape one day of recordings and filter for PACE-related docs."""
        # The recorder portal uses ASP.NET WebForms with __VIEWSTATE.
        # Step 1: GET the search form to extract __VIEWSTATE.
        resp = await self._get_with_retry(RECORDER_SEARCH_URL)
        soup = BeautifulSoup(resp.text, "lxml")

        viewstate = _extract_hidden(soup, "__VIEWSTATE")
        event_validation = _extract_hidden(soup, "__EVENTVALIDATION")

        # Step 2: POST the search form.
        date_str = day.strftime("%m/%d/%Y")
        form_data = {
            "__VIEWSTATE": viewstate,
            "__EVENTVALIDATION": event_validation,
            "ctl00$ContentPlaceHolder1$txtStartDate": date_str,
            "ctl00$ContentPlaceHolder1$txtEndDate": date_str,
            "ctl00$ContentPlaceHolder1$btnSearch": "Search",
        }

        search_resp = await self._client.get(
            RECORDER_SEARCH_URL,
            # httpx POST via content= for form-encoded
        )
        # NOTE: Full form POST implementation requires session cookies.
        # This is a structural placeholder — implement with playwright for JS-heavy portals.
        # See scripts/recorder_playwright.py for the Playwright-based implementation.
        self.log.warning("recorder.portal_requires_session", note="Use Playwright scraper or CPRA export")
        return []

    async def save(self, record: dict[str, Any]) -> None:
        """Write raw record to filesystem; DB upsert handled by processing pipeline."""
        doc_num = record.get("document_number", "unknown")
        self._write_raw(f"doc_{doc_num}", record)

    @staticmethod
    async def load_from_csv(csv_path: str) -> AsyncGenerator[dict[str, Any], None]:
        """
        Load PACE documents from a CPRA-provided CSV export.
        Expected columns: document_number, recording_date, document_type,
                          grantor, grantee, apn, consideration_amount
        """
        import csv
        import aiofiles

        async with aiofiles.open(csv_path, encoding="utf-8") as f:
            content = await f.read()

        reader = csv.DictReader(content.splitlines())
        for row in reader:
            grantee = row.get("grantee", "")
            doc_type = row.get("document_type", "").upper()
            is_pace = (
                doc_type in PACE_DOC_TYPES
                or bool(PACE_GRANTEE_KEYWORDS.search(grantee))
            )
            yield {
                **row,
                "is_pace_related": is_pace,
                "source": "recorder_cpra_export",
            }


def _extract_hidden(soup: BeautifulSoup, name: str) -> str:
    tag = soup.find("input", {"name": name})
    return tag["value"] if tag else ""  # type: ignore[index]
