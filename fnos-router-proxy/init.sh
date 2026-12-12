#!/bin/sh
# 中兴路由管家 - 飞牛 NAS / Linux 一键部署（SSH 方式）
# 用法：ssh 登录 NAS → 进入本项目目录 → sh init.sh
set -e

echo "=============================================="
echo " 中兴路由管家 · Docker 部署"
echo "=============================================="

# 1. 生成 .env
if [ ! -f .env ]; then
  cp .env.example .env
  TOKEN=$(head -c 24 /dev/urandom | tr -dc 'a-zA-Z0-9' | head -c 16)
  # 兼容没有 /dev/urandom 的环境
  [ -z "$TOKEN" ] && TOKEN="zte$(date +%s)%CHANGEME"
  sed -i "s|change-me-to-a-long-random-string|$TOKEN|g" .env
  echo "[1/3] 已生成 .env，访问码=$TOKEN"
else
  echo "[1/3] 已存在 .env，跳过生成"
fi

# 2. 检查 docker / compose
if ! command -v docker >/dev/null 2>&1; then
  echo "[错误] 未找到 docker，请先在飞牛应用中心安装 Docker。" >&2
  exit 1
fi
if docker compose version >/dev/null 2>&1; then
  DC="docker compose"
elif command -v docker-compose >/dev/null 2>&1; then
  DC="docker-compose"
else
  echo "[错误] 未找到 docker compose。" >&2
  exit 1
fi

# 3. 构建并启动
echo "[2/3] 构建镜像并启动（首次需拉 Python 镜像+装依赖，约 1-3 分钟）..."
$DC up -d --build

echo "[3/3] 完成。容器状态："
$DC ps

echo ""
echo "=============================================="
echo " 打开面板：  http://NAS的IP:$(grep ZTE_PORT .env | cut -d= -f2 | tr -d ' ')/?t=$(grep ZTE_TOKEN .env | cut -d= -f2 | tr -d ' ')"
echo " 路由器地址：$(grep ZTE_HOST .env | cut -d= -f2 | tr -d ' ')"
echo "=============================================="
echo " 提示：进面板后仍需输入路由器后台密码登录。"
echo " 外网访问见 README.md（Cloudflare Tunnel / 端口映射）。"
