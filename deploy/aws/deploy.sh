#!/usr/bin/env bash
# Build and roll out BridgeLink on the EC2 host. Run from the repo root on the server:  deploy/aws/deploy.sh
# Steps: pull → build images → migrate (one-off) → collect static → restart → health check. Safe to re-run.
set -euo pipefail
cd "$(dirname "$0")/../.."
ENV=deploy/aws/.env.production
[ -f "$ENV" ] || { echo "Missing $ENV (copy deploy/aws/.env.production.example and fill it)"; exit 1; }
DC="docker compose -f deploy/aws/docker-compose.prod.yml --env-file $ENV"
git pull --ff-only
$DC build
$DC run --rm --no-deps backend python manage.py check --deploy --fail-level ERROR
$DC run --rm --no-deps backend python manage.py migrate --noinput
$DC run --rm --no-deps backend python manage.py sync_roles
$DC run --rm --no-deps backend python manage.py collectstatic --noinput >/dev/null
$DC up -d --remove-orphans
for i in $(seq 1 30); do
  if $DC exec -T backend python -c "import urllib.request;urllib.request.urlopen('http://localhost:8000/api/v1/health',timeout=5)" 2>/dev/null; then
    echo "BridgeLink is up: https://$(grep ^DOMAIN= $ENV | cut -d= -f2)"; docker image prune -f >/dev/null; exit 0; fi
  sleep 5
done
echo "Health check failed — see: $DC logs --tail=100 backend"; exit 1
