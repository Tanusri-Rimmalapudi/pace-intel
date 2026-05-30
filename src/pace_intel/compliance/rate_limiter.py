"""
Centralised rate-limiting and robots.txt compliance for all external requests.

Each source gets its own token-bucket limiter configured from settings.
The RateLimitedClient wraps httpx.AsyncClient and enforces both the bucket
and a mandatory robots.txt check on first access to any host.
"""
import asyncio
import time
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import httpx
from aiolimiter import AsyncLimiter

from pace_intel.config import settings
from pace_intel.observability.logging import get_logger
from pace_intel.observability.metrics import http_request_duration_seconds, http_requests_total, rate_limit_waits_total

log = get_logger(__name__)

# Per-source limiters keyed by source name
_LIMITERS: dict[str, AsyncLimiter] = {
    "recorder": AsyncLimiter(settings.rate_limit_recorder, 1),
    "assessor": AsyncLimiter(settings.rate_limit_assessor, 1),
    "caeatfa": AsyncLimiter(settings.rate_limit_caeatfa, 1),
    "dfpi": AsyncLimiter(settings.rate_limit_dfpi, 1),
    "default": AsyncLimiter(0.5, 1),
}

_ROBOTS_CACHE: dict[str, RobotFileParser] = {}
_ROBOTS_LOCK = asyncio.Lock()

USER_AGENT = (
    "PACEIntelBot/0.1 (public-record research; "
    "contact: your-email@university.edu; "
    "https://github.com/your-org/pace-intel)"
)


async def _fetch_robots(base_url: str, client: httpx.AsyncClient) -> RobotFileParser:
    robots_url = urljoin(base_url, "/robots.txt")
    rp = RobotFileParser()
    rp.set_url(robots_url)
    try:
        resp = await client.get(robots_url, timeout=10)
        if resp.status_code == 200:
            rp.parse(resp.text.splitlines())
        else:
            rp.allow_all = True
    except Exception:
        rp.allow_all = True
    return rp


async def can_fetch(url: str, client: httpx.AsyncClient) -> bool:
    parsed = urlparse(url)
    base = f"{parsed.scheme}://{parsed.netloc}"
    async with _ROBOTS_LOCK:
        if base not in _ROBOTS_CACHE:
            _ROBOTS_CACHE[base] = await _fetch_robots(base, client)
    return _ROBOTS_CACHE[base].can_fetch(USER_AGENT, url)


class RateLimitedClient:
    """Async HTTP client with per-source rate limiting and robots.txt compliance."""

    def __init__(self, source: str, *, verify_robots: bool = True, **client_kwargs: object) -> None:
        self.source = source
        self.verify_robots = verify_robots
        self._limiter = _LIMITERS.get(source, _LIMITERS["default"])
        self._client = httpx.AsyncClient(
            headers={"User-Agent": USER_AGENT},
            timeout=httpx.Timeout(30.0),
            follow_redirects=True,
            **client_kwargs,  # type: ignore[arg-type]
        )

    async def __aenter__(self) -> "RateLimitedClient":
        await self._client.__aenter__()
        return self

    async def __aexit__(self, *args: object) -> None:
        await self._client.__aexit__(*args)

    async def get(self, url: str, **kwargs: object) -> httpx.Response:
        if self.verify_robots and not await can_fetch(url, self._client):
            raise PermissionError(f"robots.txt disallows fetching {url}")

        if not self._limiter.has_capacity(1):
            rate_limit_waits_total.labels(source=self.source).inc()

        async with self._limiter:
            t0 = time.perf_counter()
            try:
                resp = await self._client.get(url, **kwargs)  # type: ignore[arg-type]
                elapsed = time.perf_counter() - t0
                http_requests_total.labels(source=self.source, status_code=resp.status_code).inc()
                http_request_duration_seconds.labels(source=self.source).observe(elapsed)
                log.debug("http.get", source=self.source, url=url, status=resp.status_code, elapsed_ms=round(elapsed * 1000))
                resp.raise_for_status()
                return resp
            except httpx.HTTPStatusError as exc:
                elapsed = time.perf_counter() - t0
                http_requests_total.labels(source=self.source, status_code=exc.response.status_code).inc()
                http_request_duration_seconds.labels(source=self.source).observe(elapsed)
                raise
