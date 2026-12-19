"""Render the apps' SVG icons to Windows .ico files in .venv/icons (used by make-shortcuts.ps1).
Run with the suite's Python:  .venv\\Scripts\\python make_icons.py"""
import os
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

ROOT = os.path.dirname(os.path.abspath(__file__))
ICONS = {"sarsa": os.path.join("sarsa", "sarsa", "static", "sarsa.svg"),
         "kulo": os.path.join("kulo", "kulo", "icon.svg"),
         "hain": os.path.join("hain", "hain", "icon.svg")}


def main() -> int:
    out_dir = os.path.join(ROOT, ".venv", "icons")
    os.makedirs(out_dir, exist_ok=True)
    app = QGuiApplication(["x", "-platform", "offscreen"])  # noqa: F841 - Qt needs an app for painting
    for name, rel in ICONS.items():
        svg = QSvgRenderer(os.path.join(ROOT, rel))
        img = QImage(256, 256, QImage.Format_ARGB32)
        img.fill(Qt.transparent)
        p = QPainter(img)
        svg.render(p)
        p.end()
        out = os.path.join(out_dir, name + ".ico")
        if not img.save(out, "ICO"):
            print(f"could not write {out}")
            return 1
    print(out_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
