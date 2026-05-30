"""
Base class for all data source connectors.

Every connector must implement `fetch()` which yields raw records.
The base handles rate limiting, retries, raw-file caching, and metrics.
"""
import json
from abc import ABC, abstractmethod
from collections.abc import AsyncGenerator
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from tenacity import retry, stop_after_attempt, wait_exponential

from pace_intel.compliance.rate_limiter import RateLimitedClient
from pace_intel.config import settings
from pace_intel.observability.logging import get_logger
from pace_intel.observability.metrics import ingest_duration_seconds, ingest_errors_total, ingest_records_total


class BaseConnector(ABC):
    """Abstract base for all ingestion connectors."""

    source_name: str = "unknown"

    def __init__(self) -> None:
        self.log = get_logger(f"connector.{self.source_name}")
        self.raw_dir = settings.raw_data_dir / self.source_name
        self.raw_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------
    # Public interface
    # ------------------------------------------------------------------

    async def run(self) -> dict[str, int]:
        """Execute a full ingest cycle; returns counts."""
        self.log.info("ingest.start", source=self.source_name)
        counts = {"fetched": 0, "saved": 0, "errors": 0}

        with ingest_duration_seconds.labels(source=self.source_name).time():
            async with RateLimitedClient(self.source_name) as client:
                self._client = client
                try:
                    async for record in self.fetch():
                        counts["fetched"] += 1
                        try:
                            await self.save(record)
                            counts["saved"] += 1
                            ingest_records_total.labels(source=self.source_name, status="ok").inc()
                        except Exception as exc:
                            counts["errors"] += 1
                            ingest_errors_total.labels(
                                source=self.source_name, error_type=type(exc).__name__
                            ).inc()
                            self.log.warning("ingest.save_error", source=self.source_name, error=str(exc))
                except Exception as exc:
                    ingest_errors_total.labels(
                        source=self.source_name, error_type=type(exc).__name__
                    ).inc()
                    self.log.error("ingest.fetch_error", source=self.source_name, error=str(exc))
                    raise

        self.log.info("ingest.complete", source=self.source_name, **counts)
        return counts

    # ------------------------------------------------------------------
    # Subclass interface
    # ------------------------------------------------------------------

    @abstractmethod
    async def fetch(self) -> AsyncGenerator[dict[str, Any], None]:
        """Yield raw records from the source. Override in each connector."""
        ...

    @abstractmethod
    async def save(self, record: dict[str, Any]) -> None:
        """Persist a single raw record (to file cache and/or DB). Override."""
        ...

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _cache_path(self, key: str, suffix: str = ".json") -> Path:
        """Return a deterministic path under raw_data_dir for caching."""
        safe_key = key.replace("/", "_").replace(" ", "_")
        return self.raw_dir / f"{safe_key}{suffix}"

    def _write_raw(self, key: str, data: Any) -> Path:
        path = self._cache_path(key)
        with path.open("w", encoding="utf-8") as f:
            json.dump({"fetched_at": datetime.now(timezone.utc).isoformat(), "data": data}, f, default=str)
        return path

    def _read_raw(self, key: str) -> Any | None:
        path = self._cache_path(key)
        if not path.exists():
            return None
        with path.open(encoding="utf-8") as f:
            return json.load(f).get("data")

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=30))
    async def _get_with_retry(self, url: str, **kwargs: Any) -> Any:
        return await self._client.get(url, **kwargs)
