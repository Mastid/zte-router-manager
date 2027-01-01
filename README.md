# 中兴路由管家（ZTE Router Manager）

一个面向中兴家用路由器（巡天 / 问天 / AX / BE 系列等新固件）的第三方管理面板，覆盖 **Android 手机端**、**Windows 桌面端**、**飞牛 NAS / 浏览器网页端** 三种形态。

> 通过路由器本地管理接口（`?_type=` / `_tag=` 体系）直连，不经过云端，所有操作都在你家局域网内完成。

---

## 一、功能一览

| 模块 | 能力 |
|---|---|
| 登录 / 会话 | 自动识别固件族并登录，密码加密传输，会话保活 |
| 首页概览 | 拓扑图（互联网 ↔ 路由器 ↔ 接入设备）、上下行实时速率、Wi-Fi 快捷卡片、在线设备数、运行状态 |
| Wi-Fi 管理 | 2.4G / 5G 开关与 SSID、密码修改与可见、二维码分享（自研离线 QR 生成，不依赖外网） |
| 终端设备 | 在线设备列表、有线 / 无线区分、MAC 与 IP、限速 / 拉黑 / 重命名 |
| 网络配置 | WAN 口状态与切换、静态 IP 绑定、双 WAN、物理 WAN 口指定、上级光猫管理 |
| Mesh 组网 | 总开关、节点重命名 / 移除、拓扑 JSON/XML 双解析 |
| 安全防护 | IPv4/IPv6 防火墙、防攻击保护、安全日志 |
| 系统工具 | 重启、维护、网络诊断、端口实况、路由器信息、兼容性检测 |
| 远程管理 | Windows 端内置内网穿透（cloudflared）能力；NAS 端支持 Cloudflare Tunnel 远程访问 |

---

## 二、三种形态

### 1. Windows 桌面版（PC 版 v1.0.0）

本地运行一个管理面板（默认 `127.0.0.1:8900`），用系统托盘常驻，附带桌面状态组件。

**安装包特性：**

- **可自定义安装目录**：向导「选择目标位置」页可自由修改（`DisableDirPage=no`），并记住上次安装路径；
- **可选任务**：创建桌面快捷方式、开机自动启动、挂载桌面组件；
- **卸载干净**：通过 Windows 标准卸载入口移除，同时清理注册表项。

**桌面组件（桌面状态卡片）：**

- 300×200 圆角渐变卡片，直接挂在桌面；
- 实时显示 **↓ 下载 / ↑ 上传网速**（2 秒刷新）；
- 显示 **在线设备数**，并区分「无线 X · 有线 Y」；
- 显示连接状态、路由器型号与地址；
- 可鼠标拖动并记住位置；左键打开面板，右键菜单支持刷新 / 始终置顶 / 隐藏 / 退出；
- 托盘图标右键菜单也能随时开关组件（「桌面组件（挂载/隐藏）」）。

**控制面板（v1.0.0 改版）：**

- 桌面宽屏下采用左侧 ZTE 蓝渐变导航（主页 / Wi-Fi / 网络 / 接入设备 / 系统）；
- 首页采用拓扑 + Wi-Fi 卡 + 统计条布局；
- 系统页改为单列手风琴折叠列表，逐项展开查看；
- 移动端自动适配为窄屏布局。

**目录结构（源码）：**

```
windows-build/
├── main.py               # 桌面主程序：进程管理、托盘、Win32 桌面组件绘制、设置持久化
├── installer.iss         # Inno Setup 安装脚本（AppId / 版本 / 任务 / 注册表 / 图标）
├── version_info.txt      # exe 版本资源（1.0.0.0）
├── make_icon.py          # 生成 app.ico
├── app.ico
├── build_windows.sh      # 一键打包：图标 → PyInstaller → 整理产物 → Inno Setup
└── res/                  # 构建时从 zte-router-lab 同步的面板资源（不入库）
```

**构建要求：**

- Windows 10/11 x64，Python 3.13（`pip install pyinstaller pycryptodome`）
- Inno Setup 7.x（`iscc.exe`，通过环境变量 `ISCC` 指定路径）
- 执行 `bash windows-build/build_windows.sh`，产物在 `windows-build/output/中兴路由管家-v1.0.0-Setup.exe`
- 安装包内含 `ZteRouterManager.exe` 与 `bin/cloudflared.exe`（远程访问用）

---

### 2. Android 手机端（APK）

内置 WebView 加载面板页面，直连路由器，应用名 **ZTEPlus**，内置 9099 系统资源面板；当前版本 **v3.2.1**。

- 构建脚本：`android-build/build.sh`（无 Gradle，纯 `aapt2 + javac + d8 + apksigner`）
- 需要本地 JDK 17 与 Android SDK build-tools / platform-34（路径见 `.gitignore`，不入库）
- 页面来源：`zte-router-lab/panel.html`，由 `android-build/make_assets.py` 注入到 APK 资源

---

### 3. 飞牛 NAS / 局域网网页端

`fnos-router-proxy/` 是一套 docker 部署包，把面板跑在 NAS 上，家里任意设备（手机 / 平板 / 电脑 / PWA）访问 NAS 地址即可管理路由器；配合 Cloudflare Tunnel 可在外网访问（无需公网 IP、自带 HTTPS）。

- 一键部署：`init.sh` 或 `docker compose up -d`
- 详细说明见 [`fnos-router-proxy/README.md`](fnos-router-proxy/README.md)

---

## 三、仓库目录

```
.
├── zte-router-lab/       # 面板主程序（panel.py 本地 HTTP 服务 + panel.html 单页前端 + 兼容层）
│   ├── panel.py          # 服务端：路由 API 代理、加解密、设备统计、静态资源
│   ├── panel.html        # 前端单文件：全部页面、组件、自研 MiniQR 二维码
│   ├── compat.py         # 固件族探测与多机型兼容
│   ├── nettools.py       # 网络诊断工具
│   └── lanwan.py         # 广域网配置
├── android-build/        # Android APK 工程与构建脚本
├── windows-build/        # Windows 桌面版（v1.0.0）
├── fnos-router-proxy/    # 飞牛 NAS / Docker 部署包
├── CHANGELOG.md          # 各版本更新日志
└── COMPATIBILITY.md      # 固件兼容性说明
```

---

## 四、运行环境变量（网页端 / NAS 端）

| 变量 | 默认值 | 说明 |
|---|---|---|
| `ZTE_HOST` | `192.168.5.1` | 路由器管理地址 |
| `ZTE_PORT` | `8900` | 面板监听端口 |
| `ZTE_BIND` | `127.0.0.1` | 设为 `0.0.0.0` 允许局域网访问（此时会自动开启访问码） |
| `ZTE_TOKEN` | 空 | 访问码；绑定非回环地址时未指定则自动生成 |
| `ZTE_DATA_DIR` | 源码目录 | 可写数据目录（日志、缓存） |
| `ZTE_RES_DIR` | 源码目录 | 只读资源目录（panel.html、web 静态资源） |
| `ZTE_CF_BIN` | 空 | cloudflared 可执行文件路径（远程访问功能） |

---

## 五、兼容性与注意

- 支持机型与接口探测策略详见 [`COMPATIBILITY.md`](COMPATIBILITY.md)；具体能力以面板内「系统设置 → 兼容性」实测结果为准。
- 本工具仅通过路由器管理接口读写配置，不做固件刷写；写入类操作请在面板内确认后再执行。
- 端口冲突时：先结束已占用进程（`taskkill /F /IM ZteRouterManager.exe`）再启动。

---

## 六、版本

- 主版本（面板 / APK / NAS）：**v3.2.1**，更新见 [`CHANGELOG.md`](CHANGELOG.md)
- Windows 桌面版：**v1.0.0**（独立版本线）
