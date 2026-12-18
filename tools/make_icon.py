"""Make the app icon (assets/icon.png and assets/icon.ico) from tools/logo.png. Run again only to change it.

With a folder as argument it writes the pictures for a Mac icon there instead (build_mac.sh does that).
"""
import struct
import sys
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, QPointF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF

ROOT = Path(__file__).resolve().parent.parent


def canvas(size):
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    return img


def full(logo, size):
    img = canvas(size)
    small = logo.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    p = QPainter(img)
    p.drawImage((size - small.width()) // 2, (size - small.height()) // 2, small)
    p.end()
    return img


def simple(size):
    """For 16 to 24 pixels, where the ring and the thin pulse would blur: the shield with a bold pulse."""
    img = canvas(size)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(size / 64, size / 64)
    shield = QPainterPath(QPointF(32, 3))
    shield.quadTo(44, 11, 58, 13)
    shield.cubicTo(59, 38, 50, 52, 32, 61)
    shield.cubicTo(14, 52, 5, 38, 6, 13)
    shield.quadTo(20, 11, 32, 3)
    rim = QLinearGradient(8, 6, 54, 56)
    rim.setColorAt(0, QColor("#19EBFF"))
    rim.setColorAt(1, QColor("#0A62FF"))
    p.setBrush(QColor("#02103A"))
    p.setPen(QPen(rim, 7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.drawPath(shield)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor("white"), 5.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.drawPolyline(QPolygonF([QPointF(*a) for a in ((15, 32), (23, 32), (29, 19), (36, 43), (41, 32), (49, 32))]))
    p.end()
    return img


def png(img):
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(buf.data())


app = QGuiApplication([])
out = ROOT / "assets"
out.mkdir(exist_ok=True)
source = QImage(str(ROOT / "tools" / "logo.png"))
if len(sys.argv) > 1:
    folder = Path(sys.argv[1])
    folder.mkdir(parents=True, exist_ok=True)
    for points, scale in ((16, 1), (16, 2), (32, 1), (32, 2), (128, 1), (128, 2), (256, 1), (256, 2), (512, 1)):
        size = points * scale
        picture = simple(size) if size <= 24 else full(source, size)
        picture.save(str(folder / f"icon_{points}x{points}{'@2x' if scale == 2 else ''}.png"))
    sys.exit()
full(source, 256).save(str(out / "icon.png"))
sizes = (16, 20, 24, 32, 40, 48, 64, 128, 256)
blobs = [png(simple(s) if s <= 24 else full(source, s)) for s in sizes]
head, offset, body = struct.pack("<HHH", 0, 1, len(sizes)), 6 + 16 * len(sizes), b""
for s, b in zip(sizes, blobs):
    head += struct.pack("<BBBBHHII", s % 256, s % 256, 0, 0, 1, 32, len(b), offset + len(body))
    body += b
(out / "icon.ico").write_bytes(head + body)
print("icon written", len(head + body), "bytes")
