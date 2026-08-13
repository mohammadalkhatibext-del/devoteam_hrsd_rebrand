#!/usr/bin/env bash
# Deploy the Devoteam AI Executive Office on the OCI VM.
# Usage: ./scripts/deploy.sh [image-tag]   (default: latest)
#
# Required env vars:
#   GHCR_TOKEN — GitHub PAT with read:packages scope for ghcr.io login
set -euo pipefail

REGISTRY="ghcr.io/mohammadalkhatibext-del"
GHCR_USER="mohammadalkhatibext-del"
TAG="${1:-latest}"
DEPLOY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

cd "$DEPLOY_DIR"

echo "==> Logging in to GitHub Container Registry..."
echo "$GHCR_TOKEN" | docker login \
  ghcr.io \
  --username "$GHCR_USER" \
  --password-stdin

echo "==> Pulling images (tag: ${TAG})..."
for svc in hrsd-frontend hrsd-backend hrsd-chunker hrsd-trainer; do
  docker pull "${REGISTRY}/${svc}:${TAG}"
done

echo "==> Restarting services..."
REGISTRY="$REGISTRY" TAG="$TAG" docker compose down --timeout 30
REGISTRY="$REGISTRY" TAG="$TAG" docker compose up -d

echo "==> Deployment complete."
docker compose ps
