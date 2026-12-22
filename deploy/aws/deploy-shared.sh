#!/usr/bin/env bash
# Roll out BridgeLink on the shared small server (same EC2 as apicon.in). Images are built on a bigger machine and
# loaded here (docker load), so this host never runs npm/pip builds. Run on the server from ~/bridgelink:
#   deploy/aws/deploy-shared.sh
set -euo pipefail
cd "$(dirname "$0")/../.."
ENV=deploy/aws/.env.production
[ -f "$ENV" ] || { echo "Missing $ENV"; exit 1; }
DC="docker compose -f deploy/aws/docker-compose.prod.yml -f deploy/aws/docker-compose.shared.yml --env-file $ENV"
$DC up -d db redis searxng
$DC run --rm --no-deps backend python manage.py check --deploy --fail-level ERROR
$DC run --rm --no-deps backend python manage.py migrate --noinput
$DC up -d --no-build --remove-orphans
for i in $(seq 1 30); do
  if $DC exec -T backend python -c "import urllib.request;urllib.request.urlopen('http://localhost:8000/api/v1/health',timeout=5)" 2>/dev/null; then
    echo "BridgeLink is up: https://$(grep ^DOMAIN= $ENV | cut -d= -f2)"; docker image prune -f >/dev/null; exit 0; fi
  sleep 5
done
echo "Health check failed — see: $DC logs --tail=100 backend"; exit 1
