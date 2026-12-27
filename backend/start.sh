#!/bin/sh
# Apply migrations, then serve. One process: the models are large and threads share them.
set -e
alembic upgrade head
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
