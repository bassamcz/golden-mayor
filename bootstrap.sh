#!/usr/bin/env bash
# One command from clone to a working agent: data, OpenMetadata, glossary, certified metrics, self-check.
# Needs: Python 3.11+, Docker, gcloud (signed in, any project) for the one-time BigQuery copy.
set -euo pipefail
cd "$(dirname "$0")"

python3 -m venv .venv
.venv/bin/pip install -q -r requirements-full.txt

[ -f data/thelook.duckdb ] || .venv/bin/python load_data.py

# Docker Hub mirrors the OpenMetadata images; docker.getcollate.io rate-limits anonymous pulls.
for img in server db; do
  docker image inspect "docker.getcollate.io/openmetadata/$img:2.0.5" >/dev/null 2>&1 || {
    docker pull -q "openmetadata/$img:2.0.5"
    docker tag "openmetadata/$img:2.0.5" "docker.getcollate.io/openmetadata/$img:2.0.5"
  }
done
# ingestion (Airflow) is left out: the glossary and metrics need only the server.
docker compose -p golden-mayor-om -f openmetadata/docker-compose.yml up -d \
  mysql elasticsearch execute-migrate-all openmetadata-server

printf "waiting for OpenMetadata"
until curl -sf http://localhost:8585/api/v1/system/version >/dev/null; do printf "."; sleep 5; done; echo

.venv/bin/python openmetadata_glossary.py seed >/dev/null
.venv/bin/python metrics.py seed
.venv/bin/python metrics.py check-openmetadata
echo "Ready. Try: GLOSSARY=openmetadata METRICS=openmetadata .venv/bin/python agent.py \"what was revenue last month?\""
