#!/usr/bin/env bash
set -euo pipefail

# Wait for the DB to be ready
python -m app.backend_pre_start

# Run migrations
alembic upgrade head
