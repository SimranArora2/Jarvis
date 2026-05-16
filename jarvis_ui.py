#!/usr/bin/env python3
"""
JARVIS UI — PyQt6 overlay window
Floating, always-on-top panel with pulse animation and scrolling log.
"""

from PyQt6.QtWidgets import (
    QWidget, QLabel, QVBoxLayout, QHBoxLayout,
    QGraphicsDropShadowEffect, QSizePolicy
)
from PyQt6.QtCore  import Qt, QTimer, QPropertyAnimation, QEasingCurve, pyqtProperty
from PyQt6.QtGui   import QFont, QColor, QPainter, QPen, QBrush, QLinearGradient


# ─────────────────────────────────────────────────────────────────────────────
# Pulsing ring widget
# ─────────────────────────────────────────────────────────────────────────────
class PulseRing(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(80, 80)
        self._alpha = 180
        self._scale = 1.0

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(30)
        self._t = 0

    def _tick(self):
        import math
        self._t += 0.08
        self._scale = 1.0 + 0.12 * math.sin(self._t)
        self._alpha = int(160 + 95 * abs(math.sin(self._t)))
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        cx, cy = self.width() // 2, self.height() // 2
        r = int(28 * self._scale)

        # outer glow ring
        pen = QPen(QColor(0, 220, 255, self._alpha // 3))
        pen.setWidth(6)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(cx - r - 8, cy - r - 8, (r + 8) * 2, (r + 8) * 2)

        # main circle
        grad = QLinearGradient(cx - r, cy - r, cx + r, cy + r)
        grad.setColorAt(0, QColor(0, 200, 255, self._alpha))
        grad.setColorAt(1, QColor(0, 100, 200, self._alpha))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(grad))
        p.drawEllipse(cx - r, cy - r, r * 2, r * 2)

        # inner highlight
        p.setBrush(QBrush(QColor(255, 255, 255, 40)))
        p.drawEllipse(cx - r // 2, cy - r, r, r)


# ─────────────────────────────────────────────────────────────────────────────
# Main window
# ─────────────────────────────────────────────────────────────────────────────
class JarvisUI(QWidget):
    def __init__(self):
        super().__init__()

        self.setWindowTitle("JARVIS")
        self.setGeometry(50, 80, 360, 260)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint |
            Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

        self._build_ui()

        # Blink timer for title
        self._blink = True
        self._blink_timer = QTimer(self)
        self._blink_timer.timeout.connect(self._blink_title)
        self._blink_timer.start(600)

        # Log of last N messages
        self._log: list[str] = []

    # ── layout ────────────────────────────────────────────────────────────────
    def _build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 12, 12, 12)

        # Card background
        self._card = QWidget(self)
        self._card.setObjectName("card")
        self._card.setStyleSheet("""
            QWidget#card {
                background: rgba(5, 10, 22, 220);
                border-radius: 18px;
                border: 1px solid rgba(0, 200, 255, 80);
            }
        """)
        shadow = QGraphicsDropShadowEffect()
        shadow.setBlurRadius(30)
        shadow.setColor(QColor(0, 180, 255, 100))
        shadow.setOffset(0, 0)
        self._card.setGraphicsEffect(shadow)

        inner = QVBoxLayout(self._card)
        inner.setContentsMargins(16, 16, 16, 16)
        inner.setSpacing(8)

        # Top row: ring + title
        top = QHBoxLayout()
        self._ring = PulseRing()
        top.addWidget(self._ring, 0, Qt.AlignmentFlag.AlignVCenter)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        self._title = QLabel("JARVIS")
        self._title.setFont(QFont("Courier New", 26, QFont.Weight.Bold))
        self._title.setStyleSheet("color: #00ccff; letter-spacing: 6px;")

        self._subtitle = QLabel("M4 · macOS Tahoe")
        self._subtitle.setFont(QFont("Courier New", 9))
        self._subtitle.setStyleSheet("color: rgba(0,180,255,120);")

        title_col.addWidget(self._title)
        title_col.addWidget(self._subtitle)
        top.addLayout(title_col)
        top.addStretch()

        inner.addLayout(top)

        # Divider
        div = QLabel()
        div.setFixedHeight(1)
        div.setStyleSheet("background: rgba(0,200,255,60); margin: 2px 0;")
        inner.addWidget(div)

        # Status line
        self._status = QLabel("Initializing…")
        self._status.setFont(QFont("Courier New", 11))
        self._status.setStyleSheet("color: #e0f8ff;")
        self._status.setWordWrap(True)
        inner.addWidget(self._status)

        # Log area (last 3 lines)
        self._log_label = QLabel("")
        self._log_label.setFont(QFont("Courier New", 8))
        self._log_label.setStyleSheet("color: rgba(0,180,255,140);")
        self._log_label.setWordWrap(True)
        inner.addWidget(self._log_label)

        outer.addWidget(self._card)

    # ── public API ────────────────────────────────────────────────────────────
    def update_status(self, text: str):
        self._status.setText(text)
        self._log.append(text)
        if len(self._log) > 4:
            self._log = self._log[-4:]
        self._log_label.setText("\n".join(f"› {l}" for l in self._log[:-1]))

    # keep backward compat with any code calling update_text
    def update_text(self, text: str):
        self.update_status(text)

    # ── animations ────────────────────────────────────────────────────────────
    def _blink_title(self):
        c = "#00ccff" if self._blink else "#003344"
        self._title.setStyleSheet(f"color: {c}; letter-spacing: 6px;")
        self._blink = not self._blink

    # ── allow dragging the frameless window ───────────────────────────────────
    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = e.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):
        if e.buttons() & Qt.MouseButton.LeftButton:
            self.move(e.globalPosition().toPoint() - self._drag_pos)