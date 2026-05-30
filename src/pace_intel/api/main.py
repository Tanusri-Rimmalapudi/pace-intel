from contextlib import asynccontextmanager
from collections.abc import AsyncGenerator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from pace_intel.api.routes import analytics, pace_assessments, properties
from pace_intel.compliance.attribution import get_attribution_block
from pace_intel.observability.logging import configure_logging, get_logger
from pace_intel.observability.metrics import start_metrics_server

log = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    configure_logging()
    start_metrics_server()
    log.info("api.startup", version="0.1.0")
    yield
    log.info("api.shutdown")


app = FastAPI(
    title="PACE Intelligence API",
    description=(
        "Public-record intelligence platform for Property Assessed Clean Energy (PACE) "
        "financing adoption analysis in Riverside, CA. "
        "All data derived from public records per the California Public Records Act."
    ),
    version="0.1.0",
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET"],
    allow_headers=["*"],
)

app.include_router(properties.router, prefix="/properties", tags=["Properties"])
app.include_router(pace_assessments.router, prefix="/pace", tags=["PACE Assessments"])
app.include_router(analytics.router, prefix="/analytics", tags=["Analytics"])


@app.get("/", include_in_schema=False)
async def root() -> JSONResponse:
    return JSONResponse({
        "service": "pace-intel",
        "version": "0.1.0",
        "docs": "/docs",
        "attribution": get_attribution_block(),
    })


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
