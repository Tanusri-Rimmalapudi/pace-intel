"""
Source attribution registry.

Every data source used by this platform is registered here with its
public-record basis, terms of use, and required citation. This is checked
at startup and included in every API response and exported dataset.
"""
from dataclasses import dataclass, field
from enum import StrEnum


class RecordBasis(StrEnum):
    CALIFORNIA_PUBL_RECORDS_ACT = "California Public Records Act (Gov. Code §6250+)"
    FEDERAL_FREEDOM_OF_INFORMATION = "Federal Freedom of Information Act (5 U.S.C. §552)"
    OPEN_DATA_PORTAL = "Government Open Data Portal (no individual restriction)"
    STATUTORY_DISCLOSURE = "Statutory Disclosure Requirement"


@dataclass(frozen=True)
class DataSource:
    name: str
    agency: str
    url: str
    basis: RecordBasis
    citation: str
    terms_url: str
    restrictions: list[str] = field(default_factory=list)
    update_frequency: str = "varies"


SOURCES: dict[str, DataSource] = {
    "recorder": DataSource(
        name="County Recorder Documents",
        agency="Riverside County Recorder-Clerk",
        url="https://www.riversideca.gov/recorder/",
        basis=RecordBasis.CALIFORNIA_PUBL_RECORDS_ACT,
        citation="Riverside County Recorder-Clerk. Property document records [dataset]. Accessed via public records portal.",
        terms_url="https://www.riversideca.gov/recorder/",
        restrictions=[
            "No bulk commercial redistribution without authorization",
            "Individual lookups only via portal; bulk access requires CPRA request",
        ],
        update_frequency="daily",
    ),
    "assessor": DataSource(
        name="Assessor Property Characteristics",
        agency="Riverside County Assessor",
        url="https://www.rivcoaso.org/",
        basis=RecordBasis.CALIFORNIA_PUBL_RECORDS_ACT,
        citation="Riverside County Assessor. Assessor parcel data [dataset]. Accessed via public records portal.",
        terms_url="https://www.rivcoaso.org/",
        restrictions=[
            "Property owner contact info may not be used for commercial solicitation (Cal. Rev. & Tax. Code §408.2)",
        ],
        update_frequency="annual",
    ),
    "tax_roll": DataSource(
        name="Secured Tax Roll",
        agency="Riverside County Treasurer-Tax Collector",
        url="https://www.countytreasurer.org/",
        basis=RecordBasis.CALIFORNIA_PUBL_RECORDS_ACT,
        citation="Riverside County Treasurer-Tax Collector. Secured tax roll [dataset].",
        terms_url="https://www.countytreasurer.org/",
        restrictions=[
            "Data is point-in-time; do not represent as current tax status",
        ],
        update_frequency="annual",
    ),
    "caeatfa": DataSource(
        name="CAEATFA PACE Program Reports",
        agency="California Alternative Energy and Advanced Transportation Financing Authority",
        url="https://caeatfa.ca.gov/pace/",
        basis=RecordBasis.STATUTORY_DISCLOSURE,
        citation="California CAEATFA. PACE program administrator reports [dataset]. caeatfa.ca.gov/pace/",
        terms_url="https://caeatfa.ca.gov/",
        restrictions=[],
        update_frequency="quarterly",
    ),
    "dfpi": DataSource(
        name="DFPI PACE Licensee Registry",
        agency="California Department of Financial Protection and Innovation",
        url="https://dfpi.ca.gov/consumers/pace/",
        basis=RecordBasis.STATUTORY_DISCLOSURE,
        citation="California DFPI. PACE solicitor/administrator licensee data [dataset]. dfpi.ca.gov",
        terms_url="https://dfpi.ca.gov/",
        restrictions=[],
        update_frequency="monthly",
    ),
    "pace_programs": DataSource(
        name="PACE Program Public Disclosures",
        agency="Various PACE Administrators (Ygrene, CalFirst, Renovate America, etc.)",
        url="https://caeatfa.ca.gov/pace/",
        basis=RecordBasis.STATUTORY_DISCLOSURE,
        citation="Individual PACE program public disclosures as reported to CAEATFA.",
        terms_url="https://caeatfa.ca.gov/",
        restrictions=[
            "Financing terms are program disclosures; verify current terms with administrator",
        ],
        update_frequency="varies",
    ),
}


def get_attribution_block() -> dict[str, object]:
    """Return a dict suitable for embedding in API responses or exports."""
    return {
        "data_sources": [
            {
                "name": s.name,
                "agency": s.agency,
                "basis": s.basis,
                "citation": s.citation,
            }
            for s in SOURCES.values()
        ],
        "usage_notice": (
            "This data is derived from public records. "
            "It is provided for research and informational purposes only. "
            "Do not use owner contact information for commercial solicitation. "
            "Verify all records against primary sources before making legal or financial decisions."
        ),
        "platform": "pace-intel/0.1 (github.com/your-org/pace-intel)",
    }
