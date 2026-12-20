#!/bin/sh
set -eu

# Cloud Run Job passa os argumentos do CLI (ex.: --full, --incremental, -m src.fii.cli).
# O serviço HTTP continua usando o CMD do Dockerfile (uvicorn).
case "${1:-}" in
  -m)
    # Permite ao serviço/Job de FIIs executar `-m src.fii.cli ...` via args.
    exec python "$@"
    ;;
  -*)
    exec python -m src.cli "$@"
    ;;
esac

exec "$@"
