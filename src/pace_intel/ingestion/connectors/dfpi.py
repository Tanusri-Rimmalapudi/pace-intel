"""
California DFPI (Department of Financial Protection and Innovation) connector.

DFPI licenses and regulates PACE solicitors and administrators under
Cal. Fin. Code §22700+ (California Financing Law, PACE provisions).

Data available:
  - List of licensed PACE solicitors (contractors who can sell PACE)
  - List of licensed PACE administrators
  - License status, expiration, and disciplinary actions

Source: https://dfpi.ca.gov/consumers/pace/
The licensee lookup also uses the DFPI OLIS (Online Licensing Information System).
"""
import re
from collections.abc import AsyncGenerator
from typing import Any

from bs4 import BeautifulSoup

from pace_intel.ingestion.base import BaseConnector

DFPI_PACE_URL = "https://dfpi.ca.gov/consumers/pace/"
DFPI_OLIS_BASE = "https://docqnet.dfpi.ca.gov"

# DFPI OLIS search for PACE-licensed entities
OLIS_SEARCH_URL = f"{DFPI_OLIS_BASE}/olis/Licensees/PublicSearch"


class DfpiConnector(BaseConnector):
    source_name = "dfpi"

    async def fetch(self) -> AsyncGenerator[dict[str, Any], None]:
        async for record in self._fetch_pace_licensees():
            yield record

    async def _fetch_pace_licensees(self) -> AsyncGenerator[dict[str, Any], None]:
        """
        Scrape DFPI PACE page for licensed administrators and solicitors.
        The DFPI OLIS system provides a public licensee search — query for
        license type "PACE Administrator" and "PACE Solicitor".
        """
        cache_key = "dfpi_pace_licensees"
        cached = self._read_raw(cache_key)
        if cached:
            for item in cached:
                yield item
            return

        records: list[dict[str, Any]] = []

        try:
            resp = await self._get_with_retry(DFPI_PACE_URL)
        except Exception as exc:
            self.log.error("dfpi.fetch_failed", error=str(exc))
            return

        soup = BeautifulSoup(resp.text, "lxml")

        # Parse any embedded licensee tables from the DFPI PACE page
        for table in soup.find_all("table"):
            headers = [th.get_text(strip=True).lower().replace(" ", "_") for th in table.find_all("th")]
            if not headers:
                continue
            for row in table.find_all("tr")[1:]:
                cells = [td.get_text(strip=True) for td in row.find_all("td")]
                if not cells:
                    continue
                record: dict[str, Any] = {
                    "source": "dfpi_pace_page",
                    "record_type": "licensee",
                }
                for i, header in enumerate(headers):
                    if i < len(cells):
                        record[header] = cells[i]
                records.append(record)
                yield record

        # Parse downloadable lists (DFPI sometimes posts CSV/Excel)
        for link in soup.find_all("a", href=True):
            href: str = link["href"]
            if re.search(r"\.(csv|xlsx?)$", href, re.IGNORECASE):
                record = {
                    "url": href if href.startswith("http") else f"https://dfpi.ca.gov{href}",
                    "title": link.get_text(strip=True),
                    "source": "dfpi_download",
                    "record_type": "licensee_list_file",
                }
                records.append(record)
                yield record

        self._write_raw(cache_key, records)
        self.log.info("dfpi.licensees_fetched", count=len(records))

    async def save(self, record: dict[str, Any]) -> None:
        key = (
            record.get("license_number")
            or record.get("company_name")
            or record.get("title")
            or "unknown"
        )
        self._write_raw(f"dfpi_{str(key)[:50]}", record)

    @staticmethod
    def normalize(raw: dict[str, Any]) -> dict[str, Any]:
        """Map raw DFPI fields to PaceAdministrator schema."""
        return {
            "name": raw.get("company_name") or raw.get("name") or "",
            "dfpi_license_number": raw.get("license_number") or raw.get("license_no"),
            "status": _normalize_status(raw.get("status") or raw.get("license_status") or ""),
            "licensed_since": raw.get("original_issue_date") or raw.get("license_date"),
        }


def _normalize_status(status: str) -> str:
    status = status.upper()
    if "ACTIVE" in status or "APPROVED" in status:
        return "active"
    if "SUSPEND" in status:
        return "suspended"
    if "TERMINAT" in status or "REVOK" in status or "CANCEL" in status:
        return "terminated"
    return "unknown"
