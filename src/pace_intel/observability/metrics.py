from prometheus_client import Counter, Gauge, Histogram, start_http_server

from pace_intel.config import settings

# Ingestion metrics
ingest_records_total = Counter(
    "pace_ingest_records_total",
    "Total records ingested per source",
    ["source", "status"],
)

ingest_duration_seconds = Histogram(
    "pace_ingest_duration_seconds",
    "Time spent ingesting a batch from a source",
    ["source"],
    buckets=[1, 5, 15, 30, 60, 120, 300, 600],
)

ingest_errors_total = Counter(
    "pace_ingest_errors_total",
    "Total ingestion errors per source",
    ["source", "error_type"],
)

# Processing metrics
processing_records_total = Counter(
    "pace_processing_records_total",
    "Records processed through each pipeline stage",
    ["stage", "status"],
)

# Database metrics
db_query_duration_seconds = Histogram(
    "pace_db_query_duration_seconds",
    "Database query duration",
    ["operation", "table"],
    buckets=[0.01, 0.05, 0.1, 0.5, 1.0, 5.0],
)

# Data freshness
data_last_updated_timestamp = Gauge(
    "pace_data_last_updated_timestamp",
    "Unix timestamp of the most recent successful ingest",
    ["source"],
)

# PACE-specific
pace_assessments_total = Gauge(
    "pace_assessments_total",
    "Total active PACE assessments tracked",
    ["program"],
)

pace_assessment_amount_dollars = Gauge(
    "pace_assessment_amount_dollars_total",
    "Total dollar value of tracked PACE assessments",
    ["program"],
)

# HTTP client metrics
http_requests_total = Counter(
    "pace_http_requests_total",
    "HTTP requests made to external sources",
    ["source", "status_code"],
)

http_request_duration_seconds = Histogram(
    "pace_http_request_duration_seconds",
    "HTTP request duration to external sources",
    ["source"],
    buckets=[0.1, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0],
)

rate_limit_waits_total = Counter(
    "pace_rate_limit_waits_total",
    "Number of times a request was delayed by rate limiting",
    ["source"],
)


def start_metrics_server() -> None:
    start_http_server(settings.prometheus_port)
