"""Shared paint and spacing for the native panel and shortcut dialog."""
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QIcon, QPainter, QPixmap
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import QComboBox, QStyle, QStyleOptionComboBox, QStylePainter

BASE = "#12161d"
SURFACE = "#1c222c"
HOVER = "#28323e"
EDGE = "#354050"
TEXT = "#edf2f7"
MUTED = "#aab7c8"
ACCENT = "#68dfc4"
DANGER = "#ffacb4"

STYLE = f"""
QWidget {{ color:{TEXT}; font:13px 'Noto Sans'; }}
QWidget#panel, QDialog, QMessageBox {{ background:{BASE}; }}
QLabel, QTextBrowser, QLineEdit {{ background:transparent; border:none; }}
QWidget#header {{ border-bottom:1px solid #262e39; }}
QLabel#state, QLabel#subtitle, QLabel#info {{ color:{MUTED}; font-size:12px; }}
QLabel#headline {{ font-size:17px; font-weight:600; }}
QPushButton, QComboBox {{ border:1px solid transparent; border-radius:6px;
  background:transparent; padding:0 6px; color:#ced8e5; font-size:12px; }}
QPushButton:hover, QComboBox:hover {{ background:{HOVER}; color:{TEXT}; }}
QPushButton:pressed, QComboBox:on {{ background:{EDGE}; }}
QPushButton:checked {{ background:#1c3736; color:{ACCENT}; }}
QPushButton:checked:hover {{ background:#234744; }}
QPushButton:disabled, QComboBox:disabled, QLineEdit:disabled {{ color:#8592a3; }}
QPushButton#end {{ color:{MUTED}; }}
QPushButton#end:hover, QPushButton#end[live="true"] {{ background:#42262e; color:{DANGER}; }}
QPushButton#end[live="true"]:hover {{ background:#5a303b; }}
QTextBrowser {{ font-size:14px; selection-background-color:#315d65; selection-color:white; }}
QScrollBar:vertical {{ background:transparent; width:6px; }}
QScrollBar::handle:vertical {{ background:#4b586a; border-radius:3px; min-height:26px; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height:0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background:none; }}
QWidget#composer {{ background:{SURFACE}; border:1px solid #424e5e; border-radius:12px; }}
QWidget#composer[editing="true"] {{ border-color:#529b91; }}
QLineEdit#question {{ color:{TEXT}; placeholder-text-color:{MUTED}; font-size:14px; padding:0 4px; }}
QComboBox {{ padding:0 4px 0 5px; }}
QComboBox::drop-down {{ border:0; width:16px; }}
QComboBox::down-arrow {{ image:none; width:0; height:0; }}
QComboBox QAbstractItemView {{ background:{SURFACE}; color:{TEXT}; padding:4px;
  border:1px solid {EDGE}; selection-background-color:{HOVER}; selection-color:{ACCENT}; }}
QPushButton#ask {{ background:{ACCENT}; border-radius:8px; padding:0; }}
QPushButton#ask:hover {{ background:#90eed8; }}
QPushButton#ask:pressed {{ background:#45bda4; }}
QPushButton#ask:disabled {{ background:{EDGE}; }}
QDialog QPushButton, QKeySequenceEdit QLineEdit {{ background:{SURFACE};
  border:1px solid {EDGE}; padding:6px 10px; border-radius:6px; }}
QDialog QPushButton:default {{ background:{ACCENT}; color:{BASE}; }}
QDialog QPushButton:hover {{ background:{HOVER}; color:{TEXT}; }}
QPushButton:focus, QComboBox:focus, QKeySequenceEdit QLineEdit:focus {{ border-color:{ACCENT}; }}
QPushButton#ask:focus {{ border:2px solid white; }}
QToolTip {{ color:{TEXT}; background:{SURFACE}; border:1px solid {EDGE}; padding:4px; }}
"""

# One outline family. All dimensions are logical pixels.
_PATHS = {
    "capture": "M4 9V5a1 1 0 0 1 1-1h4m6 0h4a1 1 0 0 1 1 1v4m0 6v4a1 1 0 0 1-1 1h-4m-6 0H5a1 1 0 0 1-1-1v-4M8 8h8v8H8z",
    "display": "M4 4h16q2 0 2 2v9q0 2-2 2H4q-2 0-2-2V6q0-2 2-2ZM12 17v4m-4 0h8",
    "window": "M5 4h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2V6q0-2 2-2ZM3 9h18M7 6.5h.1M10 6.5h.1",
    "pin": "M14 3l7 7-3 1-4 5v3l-9-9h3l5-4zM10 15l-7 7",
    "settings": "M3 7h3m6 0h9M3 17h9m6 0h3M6 7a3 3 0 1 0 6 0a3 3 0 1 0-6 0M12 17a3 3 0 1 0 6 0a3 3 0 1 0-6 0",
    "send": "M12 20V4m-7 7 7-7 7 7",
    "down": "M6 9l6 6 6-6",
}


def svg(markup, width, height):
    pixmap = QPixmap(width * 2, height * 2)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    QSvgRenderer(markup.encode()).render(painter)
    painter.end()
    pixmap.setDevicePixelRatio(2)
    return pixmap


def icon(name, color=MUTED):
    path = _PATHS[name]
    markup = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">
      <path d="{path}" fill="none" stroke="{color}" stroke-width="1.8"
       stroke-linejoin="round" stroke-linecap="round"/></svg>"""
    return QIcon(svg(markup, 18, 18))


def empty_art():
    """A small selection frame and cursor, echoing the application icon."""
    return svg(f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 72">
      <defs><pattern id="dots" width="10" height="10" patternUnits="userSpaceOnUse">
        <circle cx="4" cy="4" r="1" fill="#364453"/></pattern></defs>
      <rect x="10" y="10" width="110" height="50" fill="url(#dots)"/>
      <g stroke-linecap="round" stroke-linejoin="round">
        <rect x="43" y="16" width="42" height="34" rx="6" fill="#17302f" stroke="#387b70"/>
        <path d="M53 16h-5q-5 0-5 5v5m32-10h5q5 0 5 5v5m-42 14v5q0 5 5 5h5"
              stroke="{ACCENT}" stroke-width="2.5" fill="none"/>
        <path d="M63 32l7 25 5-8 8 10 5-4-8-10 9-2z" fill="{ACCENT}" stroke="{BASE}" stroke-width="2.5"/>
      </g></svg>""", 128, 72)


class Selector(QComboBox):
    """Keep the arrow and elided label consistent across Qt platform themes."""
    def __init__(self, name):
        super().__init__()
        self.setAccessibleName(name)
        self.setMinimumContentsLength(4)
        self.setSizeAdjustPolicy(self.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumHeight(28)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.arrow = icon("down")
        self.currentTextChanged.connect(self.setToolTip)

    def paintEvent(self, event):
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        field = self.style().subControlRect(QStyle.ComplexControl.CC_ComboBox, option,
                                            QStyle.SubControl.SC_ComboBoxEditField, self)
        option.currentText = self.fontMetrics().elidedText(
            option.currentText, Qt.TextElideMode.ElideRight, field.width() - 6)
        painter = QStylePainter(self)
        painter.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, option)
        painter.drawControl(QStyle.ControlElement.CE_ComboBoxLabel, option)
        self.arrow.paint(painter, self.width() - 18, (self.height() - 14) // 2, 14, 14)
        painter.end()
