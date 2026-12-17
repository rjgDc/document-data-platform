#!/usr/bin/env bash
set -euo pipefail

# Run from the repository root.
cd "$(dirname "$0")"

# Create a local configuration if none exists.
if [ ! -f .env ]; then
    cp .env.example .env
fi

echo "Building and starting services..."
docker compose up --build -d --wait

echo "Running incremental document ingestion..."
docker compose exec -T app python -m src.pipeline.elt

echo ""
echo "Document Data Platform is ready."
echo ""
echo "API:        http://localhost:8000/docs"
echo "Health:     http://localhost:8000/health"
echo "Tests:      docker compose exec app python -m pytest -q"
echo "Evaluation: docker compose exec app python -m tests.eval_run"
echo "Stop:       docker compose down"