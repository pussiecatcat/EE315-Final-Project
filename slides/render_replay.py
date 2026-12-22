"""重建 PPT 的运行日志截图与演示动图。只读取已保存的命令输出，不改写实验。VS Code 原始截图 bits.png 单独保留。

可选依赖  PySide6、imageio-ffmpeg。截图来自只读日志窗口。动图首帧保留完整结果，
使不播放动图的文档阅读器也能显示数据。动图按日志顺序逐步显示，不用于测量速度。
"""
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_SCALE_FACTOR", "1")

import imageio_ffmpeg
from PySide6.QtCore import Qt, QRect, QRectF
from PySide6.QtGui import QColor, QFont, QFontDatabase, QImage, QPainter, QPainterPath, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import QApplication, QFrame, QPlainTextEdit

HERE = Path(__file__).resolve().parent / "media"
RECORDS = json.loads((HERE / "records.json").read_text(encoding="utf8"))["excerpts"]


def font(family, px, bold=False):
    face = QFont(family)
    face.setPixelSize(px)
    face.setBold(bold)
    return face


def log_window(lines, capacity, px, width, highlight):
    """保留原有缩进、空行与时间戳。颜色标出需要对照的字段。"""
    win = QPlainTextEdit()
    win.setReadOnly(True)
    win.setFrameShape(QFrame.Shape.NoFrame)
    win.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
    win.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    win.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    win.setStyleSheet("background:#112e38; color:#f8fcfc;")
    fixed = font("Consolas", px)
    fixed.setFamilies(["Consolas", "Microsoft YaHei"])
    win.setFont(fixed)
    win.document().setDocumentMargin(20)
    # 预留足够的行高，中文回退字体和英文字体有不同的上、下行距。
    win.resize(width, 1500)
    win.setPlainText("\n".join(lines))
    cursor = win.textCursor()
    for match in re.finditer(highlight, win.toPlainText()):
        cursor.setPosition(match.start())
        cursor.setPosition(match.end(), QTextCursor.MoveMode.KeepAnchor)
        style = QTextCharFormat()
        style.setForeground(QColor("#8af0d6" if not re.search("NAK|超时|PROBE|泛洪", match[0]) else "#ffbe80"))
        cursor.mergeCharFormat(style)
    win.show()
    QApplication.processEvents()
    doc = win.document()
    bottom = max(win.blockBoundingGeometry(doc.findBlockByNumber(i)).bottom()
                 for i in range(doc.blockCount()))
    end = int(bottom + 23)
    if capacity is not None:
        end = capacity
    if bottom > end or doc.documentLayout().documentSize().width() > width + 1:
        raise ValueError(f"日志超出窗口 {width}×{end}, {bottom}, {doc.documentLayout().documentSize()}")
    image = win.viewport().grab(QRect(0, 0, width, end)).toImage()
    win.close()
    return image


def store_gif(name, frames, fps):
    # FFmpeg 调色板仅用于编码由本脚本按日志生成的帧。没有合成、更改实验数值。
    with TemporaryDirectory() as tmp:
        for i, frame in enumerate(frames):
            if not frame.save(str(Path(tmp) / f"{i:04d}.png")):
                raise IOError("GIF 帧保存失败")
        subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-loglevel", "error",
                        "-y", "-framerate", str(fps), "-i", str(Path(tmp) / "%04d.png"),
                        "-filter_complex", "split[a][b];[a]palettegen[p];[b][p]paletteuse=dither=none",
                        "-loop", "0", str(HERE / f"{name}.gif")], check=True)
    print(name, frames[0].width(), frames[0].height(), len(frames), "frames")


def fragment_times():
    """从 RAW 的 TX/RX 行提取 8 个分片的到达时刻，按首片发送时刻对齐。"""
    events = {"TX": {}, "RX": {}}
    for line in RECORDS["slices"]["lines"]:
        m = re.search(r"\[\s*([\d.]+)s\].*?\b(TX|RX)\b.*?frag (\d)/8 (\d+)B", line)
        if m:
            t, direction, idx, length = m.groups()
            events[direction][int(idx)] = (round(float(t) * 1000), int(length))
    start = events["TX"][1][0]
    rows = [[(group[i][0] - start, group[i][1]) for i in range(1, 9)] for group in events.values()]
    assert [r[1] for r in rows[0]] == [r[1] for r in rows[1]] == [128] * 7 + [46]
    return rows


def fragment_frame(rows, t):
    img = QImage(1740, 325, QImage.Format.Format_RGB32)
    img.fill(QColor("#ffffff"))
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)

    def text(v, x, y, w, h, px, color, bold=False):
        p.setFont(font("Microsoft YaHei", px, bold))
        p.setPen(QColor(color))
        p.drawText(QRectF(x, y, w, h), Qt.AlignmentFlag.AlignCenter, str(v))

    text("相对时间", 0, 0, 175, 43, 28, "#48636a")
    text(f"{t} ms", 0, 39, 175, 42, 31, "#006960", True)
    for i in range(8):
        x = 194 + i * 194
        text(f"第 {i + 1} 片", x, 0, 178, 42, 29, "#102f35", True)
        text(f"{rows[0][i][1]} B", x, 40, 178, 38, 27, "#48636a")
    for j, row in enumerate(rows):
        y = 100 + j * 117
        text(["A 发出", "B 收到"][j], 0, y, 175, 86, 34, "#102f35", True)
        for i, (time, length) in enumerate(row):
            x = 194 + i * 194
            reached = time <= t
            color = ["#e1f1ef", "#006960"][j] if reached else "#f1f5f5"
            p.fillRect(x, y, 178, 86, QColor(color))
            text(f"{time} ms" if reached else "–", x, y, 178, 84, 33,
                 ("#006960" if j == 0 else "#ffffff") if reached else "#93abaa", True)
    p.end()
    return img


def play_icon():
    """16:9 的播放标记用作 PowerPoint 视频封面。实际视频在单击时全屏放映。"""
    frame = QImage(320, 180, QImage.Format.Format_RGB32)
    # 固定 100 dpi，保证 GUI 初始化前后生成的 PNG 分辨率元数据相同。
    frame.setDotsPerMeterX(3937)
    frame.setDotsPerMeterY(3937)
    frame.fill(QColor("#006960"))
    p = QPainter(frame)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    shape = QPainterPath()
    shape.moveTo(127, 40)
    shape.lineTo(212, 90)
    shape.lineTo(127, 140)
    shape.closeSubpath()
    p.fillPath(shape, QColor("#ffffff"))
    p.end()
    if not frame.save(str(HERE / "play.png")):
        raise IOError("播放标记保存失败")


def render():
    app = QApplication.instance() or QApplication([])
    # 可在只有文稿素材的环境独立重放。如果随附了原始录屏日志，逐行比较。
    source = json.loads((HERE / "records.json").read_text(encoding="utf8"))
    for title, part in RECORDS.items():
        file = HERE.parents[1] / source["runs"][part["run"]]["file"]
        if file.exists():
            begin = part["first"] - 1
            raw = file.read_text(encoding="utf-8-sig").splitlines()
            if raw[begin:begin + len(part["lines"])] != part["lines"]:
                raise ValueError(f"{title} 与 {file.name} 的摘录不一致")
    if os.name == "nt":
        for face in ("consola.ttf", "msyh.ttc", "msyhbd.ttc"):
            font_file = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / face
            if font_file.is_file():
                QFontDatabase.addApplicationFont(str(font_file))
    play_icon()
    plans = [
        ("slices", "tail", 14, 19, 30, r"8/8 46B|7/8 128B|938B|938 字节|True"),
        ("flood", "flood", 2, 4, 28, r"未知目的，泛洪 到端口 \[1, 2, 3\]|0x01 -> port 0|H2.not_mine=1, H4.not_mine=1"),
        ("reply", "reply", 2, 4, 29, r"查表转发 到端口 \[0\]|0x0[13] -> port [02]|地址 0x03 位于端口 2"),
        ("retx", "retx", 1, 6, 30, r"发送 NAK|NAK|超时|seq=3\b|seq=14\b"),
        ("coding", "coding", 1, 2, 28, r"交付\s+\d+/30|翻转 \d+ 个比特"),
        ("file", "file", 1, 10, 34, r"201 Created|200 OK|X-File-Size=1980|与上传内容一致|dd39db13c73a0a7f"),
    ]
    for group, name, start, end, px, pattern in plans:
        lines = RECORDS[group]["lines"][start - 1:end]
        shot = log_window(lines, None, px, 1740, pattern)
        if not shot.save(str(HERE / f"{name}.png")):
            raise IOError("日志截图保存失败")
        print(name, shot.width(), shot.height())
    flow = RECORDS["flow"]["lines"]
    frames = []
    for i in [len(flow), 4, 6, 9, 13, 14, 18, 22, 26, 30, 34, 39, 41, 43, len(flow)]:
        lines = flow[max(0, i - 7):i]
        frame = log_window(lines, 355, 32, 1500, r"PROBE|rwnd=[0-9]|消息 #\d+|已确认 8/8|收齐 8 条|窗口探测 \d+ 次")
        frames.extend([frame] * (4 if i == len(flow) else 1))
    store_gif("window", frames, 2)
    rows = fragment_times()
    total = rows[1][-1][0]
    store_gif("fragments", [fragment_frame(rows, i) for i in
                            [total] * 5 + list(range(total)) + [total] * 8], 5)


if __name__ == "__main__":
    render()
