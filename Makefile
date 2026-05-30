.PHONY: install dev lint test migrate ingest api clean

install:
	pip install -e ".[dev]"

dev:
	docker compose up -d postgres prometheus grafana
	alembic upgrade head

lint:
	ruff check src/ tests/
	ruff format --check src/ tests/
	mypy src/

format:
	ruff format src/ tests/
	ruff check --fix src/ tests/

test:
	pytest

test-fast:
	pytest -x -q --no-cov

migrate:
	alembic upgrade head

migrate-new:
	alembic revision --autogenerate -m "$(msg)"

api:
	uvicorn pace_intel.api.main:app --reload --port 8000

ingest-all:
	python -m pace_intel.pipelines.daily_ingest

ingest-recorder:
	python -m pace_intel.pipelines.daily_ingest --source recorder

ingest-assessor:
	python -m pace_intel.pipelines.daily_ingest --source assessor

backfill:
	python -m pace_intel.pipelines.backfill --start-year $(year)

clean:
	find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
	find . -type f -name "*.pyc" -delete
	rm -rf .coverage .pytest_cache htmlcov

docker-up:
	docker compose up -d

docker-down:
	docker compose down
