#!/usr/bin/env bash
# Roll out BridgeLink on the shared small server (same EC2 as apicon.in). This host never builds: images come from
# Amazon ECR (CI/CD passes the registry and the commit) or were loaded by hand (docker load), then run as :latest.
#   deploy/aws/deploy-shared.sh [<ecr registry> <commit sha>]
set -euo pipefail
cd "$(dirname "$0")/../.."
ENV=deploy/aws/.env.production
[ -f "$ENV" ] || { echo "Missing $ENV"; exit 1; }
DC="docker compose -f deploy/aws/docker-compose.prod.yml -f deploy/aws/docker-compose.shared.yml --env-file $ENV"
if [ $# -eq 2 ]; then
  REG=$1; TAG=$2
  aws ecr get-login-password --region "${AWS_REGION:-ap-south-1}" | docker login --username AWS --password-stdin "$REG" >/dev/null
  for app in backend web; do
    docker pull -q "$REG/bridgelink-$app:$TAG"
    docker tag "$REG/bridgelink-$app:$TAG" "bridgelink-$app:latest"
  done
  echo "$TAG" > deploy/aws/RELEASE
fi
$DC up -d db redis searxng
$DC run --rm --no-deps backend python manage.py check --deploy --fail-level ERROR
$DC run --rm --no-deps backend python manage.py migrate --noinput
$DC run --rm --no-deps backend python manage.py sync_roles
$DC run --rm --no-deps --user root backend sh -c "python manage.py collectstatic --noinput --clear >/dev/null"
$DC up -d --no-build --remove-orphans
for i in $(seq 1 30); do
  if $DC exec -T backend python -c "import urllib.request;urllib.request.urlopen('http://localhost:8000/api/v1/health',timeout=5)" 2>/dev/null; then
    echo "BridgeLink is up ($(cat deploy/aws/RELEASE 2>/dev/null || echo manual))"
    if [ -n "${REG:-}" ]; then  # keep only the running release of the ECR images
      docker images --format '{{.Repository}}:{{.Tag}}' | grep "^$REG/bridgelink-" | grep -v ":$TAG$" | xargs -r docker rmi >/dev/null 2>&1 || true
    fi
    docker image prune -f >/dev/null; exit 0; fi
  sleep 5
done
echo "Health check failed — see: $DC logs --tail=100 backend"; exit 1
