#!/usr/bin/env bash
set -euo pipefail

# One-command deploy from local Mac to Tencent Cloud server.
# Usage: ./scripts/remote-deploy.sh [user@host]
# Default target uses ubuntu@123.206.213.35 (Tencent Cloud Ubuntu default user).

TARGET="${1:-ubuntu@123.206.213.35}"
REMOTE_DIR="~/oversold-rebound-app"
ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"

if [[ ! -f "$ROOT_DIR/.env" ]]; then
  echo "ERROR: $ROOT_DIR/.env not found. Fill in your WeCom values first."
  exit 1
fi

echo "==> [1/4] Syncing project files to ${TARGET}:${REMOTE_DIR} ..."
ssh -o StrictHostKeyChecking=accept-new "$TARGET" "mkdir -p ${REMOTE_DIR}"

tar --exclude='.git' \
    --exclude='.venv' \
    --exclude='data' \
    --exclude='__pycache__' \
    --exclude='.DS_Store' \
    --exclude='web/node_modules' \
    --exclude='web/dist' \
    -czf - -C "$ROOT_DIR" . \
  | ssh "$TARGET" "tar -xzf - -C ${REMOTE_DIR}"

echo "==> [2/4] Building and starting Docker container on ${TARGET} ..."
ssh "$TARGET" "cd ${REMOTE_DIR} && (docker compose up -d --build || sudo docker compose up -d --build)"

echo "==> [3/4] Waiting for service health check ..."
HOST_IP="${TARGET#*@}"
for i in $(seq 1 20); do
  if curl -fsS --max-time 3 "http://${HOST_IP}:8080/health" >/dev/null 2>&1; then
    echo "==> [4/4] Service is UP! Health response:"
    curl -fsS "http://${HOST_IP}:8080/health"
    echo ""
    echo ""
    echo "Next steps:"
    echo "  1) Click '保存' on WeCom '接收消息 -> 设置API接收' page"
    echo "  2) Add ${HOST_IP} into WeCom '企业可信IP'"
    echo "  3) Run test push:  ssh ${TARGET} 'cd ${REMOTE_DIR} && (docker compose exec -T screener python -m server.cli test-push || sudo docker compose exec -T screener python -m server.cli test-push)'"
    echo "  4) Run 1-year backfill: ssh ${TARGET} 'cd ${REMOTE_DIR} && (docker compose exec -T screener python -m server.cli backfill || sudo docker compose exec -T screener python -m server.cli backfill)'"
    exit 0
  fi
  sleep 2
done

echo "WARNING: Service did not respond on http://${HOST_IP}:8080/health yet."
echo "Check firewall port 8080 and container logs: ssh ${TARGET} 'cd ${REMOTE_DIR} && sudo docker compose logs --tail=50'"
exit 1
