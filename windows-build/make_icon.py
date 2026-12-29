# -*- coding: utf-8 -*-
"""把 web/icon-192.png 包装成 Windows PNG-in-ICO 图标（无需 Pillow）"""
import os
import struct
import sys

PNG_SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       "zte-router-lab", "web", "icon-192.png")
ICO_OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app.ico")

png = open(PNG_SRC, "rb").read()
if png[:8] != b"\x89PNG\r\n\x1a\n":
    sys.exit("源图不是 PNG: " + PNG_SRC)
w = struct.unpack(">I", png[16:20])[0]
h = struct.unpack(">I", png[20:24])[0]
if w > 256 or h > 256:
    sys.exit("ICO 内嵌 PNG 尺寸不能超过 256: %dx%d" % (w, h))
bw = w if w < 256 else 0
bh = h if h < 256 else 0
header = struct.pack("<HHH", 0, 1, 1)
entry = struct.pack("<BBBBHHII", bw, bh, 0, 0, 1, 32, len(png), 6 + 16)
open(ICO_OUT, "wb").write(header + entry + png)
print("ICO 生成:", ICO_OUT, "%dx%d, %d bytes" % (w, h, os.path.getsize(ICO_OUT)))
