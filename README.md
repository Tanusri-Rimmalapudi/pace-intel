# PACE Intelligence Platform

A modular, observable public-record intelligence platform for analyzing
**Property Assessed Clean Energy (PACE)** financing adoption across
**Riverside, California**.

## What it does

Ingests six public-record data sources, links them on Assessor Parcel Number (APN),
and exposes a REST API and analytics queries revealing where, when, and by whom
PACE assessments are being placed in Riverside.

| Source | Agency | Access Method |
|--------|--------|---------------|
| County Recorder documents | Riverside County Recorder-Clerk | Portal scrape + CPRA export |
| Assessor property data | Riverside County Assessor | Socrata open data API |
| Secured tax roll | Riverside County Tax Collector | Open data + CPRA export |
| PACE program terms | CAEATFA-approved administrators | Public disclosures |
| CAEATFA program reports | CA Alternative Energy Authority | Web scrape |
| DFPI licensee registry | CA Dept. of Financial Protection | Web scrape |

## Architecture

```
data sources → connectors → raw cache (filesystem)
                          → normalize → postgres
                                     → FastAPI  →  /analytics/adoption-trend
                                                →  /analytics/by-zip
                                                →  /analytics/by-program
                                                →  /properties/{apn}
                                                →  /pace/
```

### Key design choices

- **Modularity**: each data source is an isolated `BaseConnector` subclass. Add a new source by subclassing and registering in the pipeline.
- **Raw-first caching**: every HTTP response is written to `data/raw/{source}/` before normalization. Pipelines are fully re-runnable without re-hitting sources.
- **Observability**: Prometheus metrics on every ingest run (duration, records, errors, data freshness). Grafana dashboard included.
- **Legal compliance**: `compliance/attribution.py` tracks every source's legal basis; `compliance/rate_limiter.py` enforces per-source rate limits and checks `robots.txt` before fetching.

## Quickstart

### Prerequisites
- Python 3.12+
- Docker Desktop (for Postgres + Grafana)
- Git

### Setup

```bash
git clone https://github.com/YOUR_ORG/pace-intel
cd pace-intel

# Copy and edit environment variables
cp .env.example .env

# Start infrastructure
make dev        # starts Postgres, Prometheus, Grafana; runs migrations

# Install Python dependencies
make install

# Run ingestion (start with lightweight sources)
make ingest-all
```

### Getting Data

**Assessor data** (free, no auth required):
```bash
make ingest-assessor
```

**CAEATFA & DFPI** (free, public pages):
```bash
make ingest-caeatfa
```

**County Recorder** — two options:

1. **CPRA request** (recommended for bulk backfill): email `recorder@rivco.org`,
   cite the California Public Records Act (Gov. Code §6250), request a CSV of all
   documents with type "NOTICE OF ASSESSMENT" or grantee containing "PACE" for
   the date range you need. Then:
   ```bash
   python -c "
   import asyncio
   from pace_intel.ingestion.connectors.county_recorder import CountyRecorderConnector
   asyncio.run(list(CountyRecorderConnector.load_from_csv('your-export.csv')))
   "
   ```

2. **Incremental scrape** (7-day window): `make ingest-recorder`

### API

```bash
make api   # runs on http://localhost:8000
# Docs: http://localhost:8000/docs
```

Example queries:
```bash
# PACE adoption trend by month
curl http://localhost:8000/analytics/adoption-trend

# Assessments by ZIP code
curl http://localhost:8000/analytics/by-zip

# All PACE data for a specific parcel
curl http://localhost:8000/properties/123-456-789
```

### Observability

- Metrics: http://localhost:9090 (Prometheus)
- Dashboards: http://localhost:3000 (Grafana, admin/admin)

## Project structure

```
src/pace_intel/
├── config.py                  # Pydantic settings (env-driven)
├── ingestion/
│   ├── base.py                # BaseConnector: fetch → cache → save
│   └── connectors/
│       ├── county_recorder.py # Recorder-Clerk (CPRA + portal)
│       ├── assessor.py        # Assessor Socrata API
│       ├── tax_roll.py        # Secured tax roll
│       ├── caeatfa.py         # CAEATFA program reports
│       ├── dfpi.py            # DFPI licensee registry
│       └── pace_programs.py   # Known PACE administrator metadata
├── storage/
│   ├── models.py              # SQLAlchemy ORM (Parcel, PaceAssessment, ...)
│   ├── database.py            # Async engine + session factory
│   └── repository.py          # All DB queries (no raw SQL in routes)
├── processing/
│   ├── normalize.py           # Type coercion and field mapping
│   └── linker.py              # APN-based entity resolution
├── pipelines/
│   └── daily_ingest.py        # Prefect flow orchestrating all sources
├── observability/
│   ├── logging.py             # structlog (JSON in prod, color in dev)
│   └── metrics.py             # Prometheus counters/histograms/gauges
├── compliance/
│   ├── rate_limiter.py        # Per-source token-bucket + robots.txt check
│   └── attribution.py         # Source registry with legal basis & citations
└── api/
    ├── main.py                # FastAPI app + lifespan
    └── routes/
        ├── analytics.py       # /analytics/adoption-trend, by-zip, by-program
        ├── pace_assessments.py # /pace/ list endpoint
        └── properties.py      # /properties/{apn} detail
```

## Legal & compliance

All data ingested by this platform is derived from public records. Key constraints:

- **Assessor data**: owner names/addresses may not be used for commercial solicitation (Cal. Rev. & Tax. Code §408.2).
- **Recorder data**: individual portal lookups only; bulk access requires a formal CPRA request.
- **Rate limiting**: all connectors enforce per-source rate limits (default 0.5–1 req/sec) to avoid burdening government servers.
- **robots.txt**: the `RateLimitedClient` checks and respects `robots.txt` before any request.
- **Attribution**: every API response includes a full attribution block. Every export must include source citations.

## Adding a new data source

1. Create `src/pace_intel/ingestion/connectors/my_source.py` extending `BaseConnector`
2. Implement `fetch()` (async generator of raw dicts) and `save()`
3. Add a `DataSource` entry in `compliance/attribution.py`
4. Add a `@task` in `pipelines/daily_ingest.py`
5. Add tests in `tests/test_ingestion/`

## Contributing

This is a student research project. PRs welcome. Please respect all data source
terms of use and rate limits.
