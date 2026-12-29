#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"

ROOT="$(cd .. && pwd)"
LAB="$ROOT/zte-router-lab"
ISCC="${ISCC:-C:/Users/Administrator/AppData/Local/Temp/innosetup/iscc.exe}"

echo "[1/6] 生成图标"
python make_icon.py

echo "[2/6] 同步最新面板资源（含全部历史修复）"
mkdir -p res
cp -f "$LAB/panel.html" res/panel.html
rm -rf res/web
cp -r "$LAB/web" res/web

echo "[3/6] 检查 Python 依赖"
python -c "import PyInstaller, Crypto.Cipher.AES; print('deps OK')"

echo "[4/6] PyInstaller 打包单文件主程序"
python -m PyInstaller --noconfirm --clean --onefile --windowed \
  --name ZteRouterManager \
  --icon app.ico \
  --version-file version_info.txt \
  --paths "$LAB" \
  --add-data "res/panel.html;." \
  --add-data "res/web;web" \
  --hidden-import Crypto.Cipher.AES \
  --hidden-import Crypto.PublicKey.RSA \
  --distpath dist --workpath build --specpath . \
  main.py > build_pyi.log 2>&1 || { tail -40 build_pyi.log; exit 1; }
tail -12 build_pyi.log

echo "[5/6] 整理主程序并附带 cloudflared.exe（内网穿透/远程访问功能）"
mkdir -p dist/ZteRouterManager/bin
if [ -f dist/ZteRouterManager.exe ]; then
  mv -f dist/ZteRouterManager.exe dist/ZteRouterManager/ZteRouterManager.exe
fi
cp -f "$LAB/bin/cloudflared.exe" dist/ZteRouterManager/bin/cloudflared.exe

echo "[6/6] Inno Setup 编译 exe 安装包"
"$ISCC" //O+ installer.iss > build_iss.log 2>&1 || { tail -30 build_iss.log; exit 1; }
tail -8 build_iss.log
ls -lh output/*.exe
