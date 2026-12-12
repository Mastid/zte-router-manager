# 中兴路由管家 - 飞牛 NAS / 通用 Docker 部署镜像
# 基于 Python 官方 slim 镜像，仅依赖 pycryptodome
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    TZ=Asia/Shanghai

WORKDIR /app

# 国内机器可按需换源；默认用官方源，装不上再打开下面这行
# RUN pip config set global.index-url https://pypi.tuna.tsinghua.edu.cn/simple
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

# 面板源码
COPY app/ /app/

# ZTE_PORT 由环境变量覆盖；host 网络下直接监听 NAS 的该端口
EXPOSE 8900

CMD ["python", "/app/panel.py"]
