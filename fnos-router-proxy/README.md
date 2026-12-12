# 中兴路由管家 · 飞牛 NAS 远程管理方案

把「中兴路由管家」面板跑在飞牛 NAS（fnOS）上，实现：

- **在家**：手机 / 电脑 / PWA 通过 NAS 内网地址管理路由器（DHCP、Wi-Fi、端口、Mesh、安全防护等）。
- **在外**：通过 Cloudflare Tunnel（无需公网 IP、自带 HTTPS）或端口映射，远程打开同一个面板管理路由器。

> 面板本身就去访问你家路由器的后台接口（`ZTE_HOST`），所以 NAS 必须和路由器在同一个局域网、且能访问到路由器管理页。

---

## 目录结构

```
fnos-router-proxy/
├── app/                       # 面板程序（panel.py + 静态页 + web 资源）
│   ├── panel.py  compat.py  nettools.py  lanwan.py
│   ├── panel.html  token_mode.txt
│   └── web/                   # PWA 图标 / manifest
├── Dockerfile                 # 镜像定义（Python 3.11 + pycryptodome）
├── requirements.txt
├── docker-compose.yml         # 主部署文件（host 网络）
├── docker-compose.bridge.yml  # 可选：bridge 网络覆盖
├── docker-compose.tunnel.yml  # 可选：Cloudflare Tunnel
├── .env.example               # 配置样例
├── init.sh                    # SSH 一键部署脚本
└── README.md                  # 本文档
```

---

## 一、快速部署（飞牛 NAS 图形界面，推荐）

1. 在飞牛文件管理器里新建一个文件夹，例如 `docker/zte-router`，把本目录**全部内容**上传进去（含 `app/` 子目录、`docker-compose.yml`、`Dockerfile`、`requirements.txt`）。
2. 打开飞牛桌面 → **Docker** → 左侧 **Compose** → 右上角 **新增项目**。
3. 填写：
   - 项目名称：`zte-router`
   - 路径：选刚才建的 `docker/zte-router`
   - 来源：**创建 docker-compose.yml**（把 `docker-compose.yml` 内容粘贴进去；如果已上传文件，也可直接用文件）
4. 先改两个关键值（直接改 yml 里的环境变量，或建 `.env` 文件）：
   - `ZTE_HOST`：改成你家路由器后台地址，比如 `192.168.1.1` / `192.168.5.1`
   - `ZTE_TOKEN`：改成你自己的强随机串（这就是访问码）
5. 勾选立即启动 → 完成。首次会拉 Python 镜像 + 装依赖，约 1~3 分钟。
6. 容器变绿后，浏览器打开：

```
http://NAS的IP:8900/?t=你的访问码
```

7. 进入面板后，**输入你家路由器的后台密码登录**即可开始管理。

---

## 二、SSH 一键部署（可选）

ssh 登录 NAS，进入项目目录执行：

```bash
cd /vol1/1000/docker/zte-router   # 换成你的实际路径
sh init.sh
```

脚本会自动生成 `.env`（含随机访问码）、构建镜像并启动，最后打印访问地址。之后改配置直接编辑 `.env`，再 `docker compose up -d` 即可。

常用命令：

```bash
docker compose ps          # 看状态
docker compose logs -f     # 看日志
docker compose restart     # 重启
docker compose down        # 停止并删除容器
```

---

## 三、外网访问（三种方案，按你的网络条件选）

### 方案 A：Cloudflare 正式 Tunnel（★固定域名，永久稳定）

适合大多数家庭宽带（没有公网 IPv4），自带 HTTPS、固定域名、不用开任何端口。前提是有一个**已托管到 Cloudflare 的域名**（NS 在 Cloudflare）。

#### A-1 全自动脚本（推荐，一条命令搞定）

写一个脚本把「建隧道 → 取 token → 加 DNS CNAME → 配 ingress → 写 .env → 起容器 → 验证」全部自动完成：

1. 到 Cloudflare **My Profile → API Tokens → Create Token**，建一个自定义 token，权限加两条：
   - `Account` → `Cloudflare Tunnel` → `Edit`
   - `Zone` → `DNS` → `Edit`（Zone Resources 选你的域名）
   复制生成的 token（一长串）。
2. 在 NAS 项目目录执行：

```bash
cd /vol1/1000/docker/zte-router
sudo bash setup_named_tunnel.sh <API_TOKEN> yourdomain.com router 8900
#        参数1=API token  参数2=你的域名  参数3=子域名(默认router)  参数4=面板端口(默认8900)
```

3. 脚本跑完直接打印外网地址 `https://router.yourdomain.com/?t=<访问码>`。

#### A-2 手动方式（不用 API token）

1. 进入 **Zero Trust → Networks → Tunnels → Create a tunnel**（选 Cloudflared），建好后复制 **Token**。
2. 在 Tunnel 的 **Public Hostname** 加一条：Subdomain `router`、Domain 选你的域名、Service **HTTP** → `127.0.0.1:8900`
   > 面板是 host 网络，cloudflared 容器能直接访问宿主 `127.0.0.1:8900`；也可填 NAS 内网 IP `192.168.5.12:8900`。
3. 把 token 写进 `.env`：`CF_TUNNEL_TOKEN=你的token`，再启动：

```bash
docker compose up -d --build            # 面板
docker compose -f docker-compose.tunnel.yml up -d   # 正式隧道
```

4. 外网打开 `https://router.你的域名/?t=你的访问码`。

> 若 NAS Docker 不支持 host 网络，才用 `docker-compose.bridge.yml`（**完整独立文件，与主文件二选一，不要叠加**），此时 Service 填 `zte-router-proxy:8900`。

> 正式隧道与 Quick Tunnel（方案 A2）可同时跑，互不冲突；确认正式域名稳定后，可停掉 Quick：`sudo docker rm -f zte-cf-quick`。

### 方案 A2：Quick Tunnel（★最快，无需账号/域名/token，先配好就用）

不想注册 Cloudflare、也没有托管域名时，用临时快速隧道，一条命令即可拿到 `https://随机.trycloudflare.com` 外网地址。已在你的 NAS 上实际跑通：

```bash
cd /vol1/1000/docker/zte-router
sudo docker compose -f docker-compose.quick.yml up -d
# 查看分配到的外网地址
sudo docker logs zte-cf-quick 2>&1 | grep trycloudflare
```

- 面板本身保持 host 网络（默认 `docker compose up -d`），Quick Tunnel 用 host 网络直接连 `127.0.0.1:8900`。
- 容器已设 `restart: unless-stopped`，NAS 重启自动拉起。
- **注意**：随机域名每次重建容器都会变；要长期固定的漂亮域名，用上面的方案 A（正式 token）。
- 当前实际地址记在 `CF_QUICK_URL.txt`。

### 方案 B：公网 IP + 端口映射（有公网 IPv4）

1. 确认宽带是公网 IP（光猫桥接 + 路由器 PPPoE，且 WAN 口 IP 与百度查的 IP 一致）。
2. 在路由器做端口映射：外部端口（如 `18900`）→ 内网 `NAS_IP:8900`。
3. 外网打开 `http://你的公网IP:18900/?t=你的访问码`。
4. 建议加 HTTPS：用 Cloudflare 的免费证书 + 反代，或申请域名 + Let's Encrypt。**裸 HTTP 传管理密码有风险，强烈建议套 HTTPS 或改用方案 A。**

### 方案 C：IPv6（很多宽带免费有公网 IPv6）

1. 确认 NAS 拿到了公网 IPv6 地址（飞牛网络里能看到，形如 `240...`）。
2. 面板 host 网络监听 IPv4；如需 IPv6，可在光猫/路由器放行或让 NAS 防火墙允许 8900 端口。
3. 外网（手机 5G / 有 IPv6 的网络）打开 `http://[NAS的IPv6]:8900/?t=你的访问码`。

---

## 四、访问码与登录（两层保护）

| 层 | 是什么 | 在哪设 |
|---|---|---|
| 面板访问码 | 打开面板地址时的 `?t=` 参数，防外人进入面板 | 环境变量 `ZTE_TOKEN` |
| 路由器登录 | 进面板后管理路由器要输的后台密码 | 面板内登录框，输你家路由器密码 |

- 访问码一旦拼对一次，浏览器会记 cookie，之后直接开 `http://NAS:8900/` 即可，不用每次带 `?t=`。
- **务必**把 `ZTE_TOKEN` 改成强随机串，别用默认值；外网暴露时这是第一道门。

---

## 五、常见问题

**Q：容器起不来 / 端口连不上？**
- 看日志：`docker compose logs -f`。
- host 网络下确认 NAS 的 8900 没被占用：`ss -lntp | grep 8900`。占用就改 `ZTE_PORT`。

**Q：NAS 的 Docker 不支持 host 网络？**
- 用 bridge：把 `docker-compose.bridge.yml` 的覆盖加上（见文件说明），或删掉主 yml 里的 `network_mode: host` 并加 `ports`。bridge 通常也能访问路由器局域网地址。

**Q：面板里读不到路由器 / 一直转圈？**
- 确认 `ZTE_HOST` 填的是路由器后台地址（浏览器打开 `https://该地址` 能看到中兴登录页）。
- 确认 NAS 能访问该地址：在 NAS 上 `curl -k https://你的路由器IP/`。

**Q：拉镜像失败？**
- 飞牛 Docker → 镜像仓库 → 仓库设置，换成国内加速源（如 `https://docker.1ms.run`、`https://docker.1panel.live`），重启 Docker 服务再试。

**Q：装依赖 pycryptodome 失败？**
- 打开 Dockerfile 里那行国内 pip 源注释，`pip config set global.index-url https://pypi.tuna.tsinghua.edu.cn/simple`，重新 build。

**Q：我想直接打开路由器的原厂管理后台页面（而不是这个面板）？**
- 可以用 Nginx/Caddy 反代到路由器。但原厂后台是 HTTPS 自签证书，反代要加 `proxy_ssl_verify off`。如果你确实要这个模式，告诉我，我再补一份 `nginx.conf` 和对应 compose。当前包默认给的是功能更全、带访问码保护的「中兴路由管家」面板。

---

## 六、安全建议

- 外网访问优先用 **方案 A（Cloudflare Tunnel）**，不暴露端口、自带 HTTPS，最安全。
- 用公网端口映射时务必套 HTTPS，不要裸 HTTP 传密码。
- 访问码 `ZTE_TOKEN` 定期更换；不要在公共网络用默认token。
- 面板与路由器密码只在你自己的浏览器/会话里，不上传任何第三方（Cloudflare 只做流量中转，HTTPS 内容加密）。
