#!/usr/bin/env bash
# ============================================================
# 正式 Cloudflare Tunnel 一键配置脚本
# 全自动：创建隧道 -> 取 token -> 加 DNS CNAME -> 写 .env -> 起容器 -> 验证
# ============================================================
# 用法（在 NAS 项目目录下执行，需 root/sudo）：
#   sudo bash setup_named_tunnel.sh <API_TOKEN> <域名> [子域名] [端口]
# 例：
#   sudo bash setup_named_tunnel.sh eyJ... yourdomain.com router 8900
#
# 结果：https://router.yourdomain.com/?t=<你的访问码>
# 前置：域名已托管到 Cloudflare（NS 在 Cloudflare）。
# API Token 需权限：Account:Cloudflare Tunnel:Edit + Zone:DNS:Edit（含该域名 Zone）。
set -euo pipefail

API_TOKEN="${1:-}"
ZONE_NAME="${2:-}"
SUBDOMAIN="${3:-router}"
LOCAL_PORT="${4:-8900}"
TUNNEL_NAME="zte-router"
PROJECT_DIR="$(cd "$(dirname "$0")" && pwd)"

if [ -z "$API_TOKEN" ] || [ -z "$ZONE_NAME" ]; then
  echo "用法: sudo bash $0 <API_TOKEN> <域名> [子域名] [端口]"
  echo "例:   sudo bash $0 eyJ... yourdomain.com router 8900"
  exit 1
fi

API="https://api.cloudflare.com/client/v4"
AUTH="Authorization: Bearer ${API_TOKEN}"
JSON="Content-Type: application/json"

echo "[1/7] 校验 token 并取 Account ID ..."
VERIFY=$(curl -s -H "$AUTH" "$API/user/tokens/verify")
echo "$VERIFY" | jq -r '.success' | grep -q true || { echo "token 无效: $(echo "$VERIFY" | head -c 300)"; exit 1; }
# account id 必须从 memberships / accounts 取，verify 返回的 id 是 token 自身 id
ACCOUNT_ID=$(curl -s -H "$AUTH" "$API/user/memberships?page=1&per_page=50" | jq -r '.result[0].account.id // empty')
if [ -z "$ACCOUNT_ID" ]; then
  ACCOUNT_ID=$(curl -s -H "$AUTH" "$API/accounts" | jq -r '.result[0].id // empty')
fi
[ -z "$ACCOUNT_ID" ] && { echo "取 Account ID 失败，检查 token 权限"; exit 1; }
echo "  Account ID: $ACCOUNT_ID"

echo "[2/7] 查域名 Zone ID ..."
ZONE_ID=$(curl -s -H "$AUTH" "$API/zones?name=${ZONE_NAME}" | jq -r '.result[0].id // empty')
[ -z "$ZONE_ID" ] && { echo "找不到域名 $ZONE_NAME，确认已托管到 Cloudflare"; exit 1; }
echo "  Zone ID: $ZONE_ID"

echo "[3/7] 创建隧道 $TUNNEL_NAME ..."
CREATE=$(curl -s -X POST -H "$AUTH" -H "$JSON" \
  "$API/accounts/${ACCOUNT_ID}/cfd_tunnel" \
  --data "{\"name\":\"${TUNNEL_NAME}-$(date +%s)\",\"config_src\":\"cloudflare\"}")
TUNNEL_ID=$(echo "$CREATE" | jq -r '.result.id // empty')
[ -z "$TUNNEL_ID" ] && { echo "创建隧道失败: $(echo "$CREATE" | head -c 500)"; exit 1; }
echo "  Tunnel ID: $TUNNEL_ID"

echo "[4/7] 取隧道 token ..."
TUNNEL_TOKEN=$(curl -s -H "$AUTH" \
  "$API/accounts/${ACCOUNT_ID}/cfd_tunnel/${TUNNEL_ID}/token" | jq -r '.result // empty')
[ -z "$TUNNEL_TOKEN" ] && { echo "取 token 失败"; exit 1; }
echo "  token 长度: ${#TUNNEL_TOKEN}"

echo "[5/7] 配置 ingress（域名 -> 本地面板 ${LOCAL_PORT}）..."
FQDN="${SUBDOMAIN}.${ZONE_NAME}"
curl -s -X PUT -H "$AUTH" -H "$JSON" \
  "$API/accounts/${ACCOUNT_ID}/cfd_tunnel/${TUNNEL_ID}/configurations" \
  --data "{\"config\":{\"ingress\":[{\"hostname\":\"${FQDN}\",\"service\":\"http://127.0.0.1:${LOCAL_PORT}\"},{\"service\":\"http_status:404\"}]}}" \
  | jq -r '.success' | grep -q true || { echo "ingress 配置失败"; exit 1; }
echo "  ${FQDN} -> http://127.0.0.1:${LOCAL_PORT}"

echo "[6/7] 添加 DNS CNAME 记录 ..."
curl -s -X POST -H "$AUTH" -H "$JSON" \
  "$API/zones/${ZONE_ID}/dns_records" \
  --data "{\"type\":\"CNAME\",\"name\":\"${SUBDOMAIN}\",\"content\":\"${TUNNEL_ID}.cfargotunnel.com\",\"ttl\":1,\"proxied\":true}" \
  | jq -r '.success' | grep -q true || echo "  DNS 记录可能已存在，继续"
echo "  ${FQDN} CNAME -> ${TUNNEL_ID}.cfargotunnel.com"

echo "[7/7] 写 .env 并启动隧道容器 ..."
cd "$PROJECT_DIR"
if grep -q '^CF_TUNNEL_TOKEN=' .env 2>/dev/null; then
  sed -i "s|^CF_TUNNEL_TOKEN=.*|CF_TUNNEL_TOKEN=${TUNNEL_TOKEN}|" .env
else
  echo "CF_TUNNEL_TOKEN=${TUNNEL_TOKEN}" >> .env
fi
sudo docker rm -f zte-cf-tunnel 2>/dev/null || true
sudo docker compose -f docker-compose.tunnel.yml up -d

sleep 12
echo "=== 隧道日志 ==="
sudo docker logs zte-cf-tunnel 2>&1 | grep -iE 'connection|Registered|tunnel|ERR|error' | tail -12

ACCESS_CODE=$(grep -E '^ZTE_TOKEN=' .env | cut -d= -f2-)
echo ""
echo "==================== 完成 ===================="
echo "外网地址: https://${FQDN}/?t=${ACCESS_CODE}"
echo "=============================================="
