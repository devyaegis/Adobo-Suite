"""Render pagbabasa/icon.svg to a multi-size Windows .ico (used by the Windows build)."""
import os
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

out = sys.argv[1] if len(sys.argv) > 1 else os.path.join("build", "pagbabasa.ico")
os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
app = QGuiApplication(["x", "-platform", "offscreen"])
svg = QSvgRenderer(os.path.join(os.path.dirname(os.path.abspath(__file__)), "pagbabasa", "icon.svg"))
img = QImage(256, 256, QImage.Format_ARGB32)
img.fill(Qt.transparent)
p = QPainter(img)
svg.render(p)
p.end()
if not img.save(out, "ICO"):
    img.save(out.replace(".ico", ".png"), "PNG")
    sys.exit("could not write .ico")
print(out)
