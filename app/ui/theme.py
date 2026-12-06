"""界面主题、图标与头像占位图。"""

from PyQt5.QtCore import QRectF, Qt
from PyQt5.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPixmap

QSS = """
QWidget {
    background: #17181c;
    color: #e6e6e6;
    font-family: "Microsoft YaHei UI", "Microsoft YaHei", sans-serif;
    font-size: 13px;
}
QMainWindow, QDialog { background: #17181c; }
QLabel { background: transparent; }
QLabel#appTitle { font-size: 18px; font-weight: 700; color: #ffffff; }
QLabel#badge {
    color: #ff7a7e; background: #2a1d20; border: 1px solid #4a2529;
    border-radius: 8px; padding: 1px 8px; font-size: 11px;
}
QLabel#sectionTitle { color: #9aa0a6; font-size: 12px; font-weight: 600; }
QLabel#hint { color: #7d838c; font-size: 12px; }
QLabel#errorText { color: #ff6b6e; }
QLabel#statusBarLabel { color: #9aa0a6; font-size: 12px; }

QPushButton {
    background: #262830;
    border: 1px solid #33363f;
    border-radius: 6px;
    padding: 6px 14px;
    color: #e6e6e6;
}
QPushButton:hover { background: #2e313b; border-color: #3d414c; }
QPushButton:pressed { background: #20222a; }
QPushButton:disabled { color: #6b7078; background: #1f2026; }
QPushButton#primary {
    background: #e5484d; border: 1px solid #e5484d; color: #ffffff; font-weight: 600;
}
QPushButton#primary:hover { background: #f05a5f; border-color: #f05a5f; }
QPushButton#ghost { background: transparent; border: 1px solid #33363f; }
QPushButton#ghost:hover { background: #23252d; }

QLineEdit, QPlainTextEdit, QSpinBox, QComboBox {
    background: #1f2026;
    border: 1px solid #33363f;
    border-radius: 6px;
    padding: 5px 8px;
    selection-background-color: #e5484d;
    selection-color: #ffffff;
}
QLineEdit:focus, QPlainTextEdit:focus, QSpinBox:focus, QComboBox:focus {
    border-color: #e5484d;
}
QComboBox::drop-down { border: none; width: 22px; }
QComboBox QAbstractItemView {
    background: #1f2026;
    border: 1px solid #33363f;
    selection-background-color: #343741;
    outline: none;
}

QListWidget {
    background: #1b1c21;
    border: 1px solid #2a2c34;
    border-radius: 8px;
    outline: none;
    padding: 2px;
}
QListWidget::item {
    border-radius: 8px;
    margin: 2px 3px;
}
QListWidget::item:selected { background: #262a33; }
QListWidget::item:hover { background: #22242b; }

QTableWidget {
    background: #1b1c21;
    alternate-background-color: #1d1f25;
    border: 1px solid #2a2c34;
    border-radius: 8px;
    gridline-color: #24262e;
    outline: none;
}
QTableWidget::item { padding: 4px 6px; }
QTableWidget::item:selected { background: #2b2f3a; color: #ffffff; }
QHeaderView::section {
    background: #1f2026;
    border: none;
    border-bottom: 1px solid #2a2c34;
    padding: 7px 6px;
    color: #9aa0a6;
    font-weight: 600;
}

QTabWidget::pane {
    border: 1px solid #2a2c34;
    border-radius: 8px;
    top: -1px;
}
QTabBar::tab {
    background: transparent;
    padding: 8px 18px;
    color: #8a8f98;
    border-bottom: 2px solid transparent;
}
QTabBar::tab:selected { color: #ffffff; border-bottom: 2px solid #e5484d; }
QTabBar::tab:hover { color: #d0d3d8; }

QScrollBar:vertical { background: transparent; width: 8px; margin: 2px; }
QScrollBar::handle:vertical { background: #3a3d47; border-radius: 4px; min-height: 24px; }
QScrollBar::handle:vertical:hover { background: #4a4e5a; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar:horizontal { background: transparent; height: 8px; margin: 2px; }
QScrollBar::handle:horizontal { background: #3a3d47; border-radius: 4px; min-width: 24px; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }

QMenu {
    background: #1f2026;
    border: 1px solid #33363f;
    border-radius: 6px;
    padding: 4px;
}
QMenu::item { padding: 6px 24px 6px 16px; border-radius: 4px; }
QMenu::item:selected { background: #2e313b; }

QCheckBox, QRadioButton { background: transparent; spacing: 6px; }
QCheckBox::indicator, QRadioButton::indicator { width: 14px; height: 14px; }

QGroupBox {
    border: 1px solid #2a2c34;
    border-radius: 8px;
    margin-top: 14px;
    padding: 12px 10px 8px 10px;
    font-weight: 600;
    color: #cfd3d9;
}
QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 10px;
    padding: 0 4px;
    color: #9aa0a6;
}

QStatusBar {
    background: #17181c;
    border-top: 1px solid #24262e;
    color: #9aa0a6;
}
QStatusBar QLabel { color: #9aa0a6; font-size: 12px; }
QSplitter::handle { background: transparent; width: 8px; }
QToolTip {
    background: #262830; color: #e6e6e6; border: 1px solid #3a3d47; padding: 4px;
}
"""


def make_app_icon(size: int = 64) -> QIcon:
    """红色圆角底 + 白色摄像机图标。"""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor("#e5484d"))
    painter.drawRoundedRect(QRectF(2, 2, size - 4, size - 4), size * 0.22, size * 0.22)

    # 机身
    painter.setBrush(QColor("#ffffff"))
    painter.drawRoundedRect(
        QRectF(size * 0.14, size * 0.30, size * 0.46, size * 0.40),
        size * 0.07, size * 0.07,
    )
    # 镜头
    painter.setBrush(QColor("#e5484d"))
    painter.drawEllipse(QRectF(size * 0.25, size * 0.41, size * 0.18, size * 0.18))
    # 右侧取景器
    painter.setBrush(QColor("#ffffff"))
    path = QPainterPath()
    path.moveTo(size * 0.62, size * 0.38)
    path.lineTo(size * 0.84, size * 0.28)
    path.lineTo(size * 0.84, size * 0.72)
    path.lineTo(size * 0.62, size * 0.62)
    path.closeSubpath()
    painter.drawPath(path)
    painter.end()
    return QIcon(pixmap)


def placeholder_avatar(name: str, size: int = 80) -> QPixmap:
    colors = ["#e5484d", "#3b82f6", "#10b981", "#f59e0b", "#8b5cf6", "#ec4899"]
    color = colors[abs(hash(name or "live")) % len(colors)]
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(color))
    painter.drawEllipse(0, 0, size, size)
    painter.setPen(QColor("#ffffff"))
    painter.setFont(QFont("Microsoft YaHei", int(size * 0.4), QFont.Bold))
    painter.drawText(QRectF(0, 0, size, size), Qt.AlignCenter,
                     (name or "?")[:1])
    painter.end()
    return pixmap


def rounded_pixmap(source: QPixmap, size: int = 40) -> QPixmap:
    if source.isNull():
        return placeholder_avatar("", size)
    scaled = source.scaled(size, size, Qt.KeepAspectRatioByExpanding,
                           Qt.SmoothTransformation)
    result = QPixmap(size, size)
    result.fill(Qt.transparent)
    painter = QPainter(result)
    painter.setRenderHint(QPainter.Antialiasing)
    path = QPainterPath()
    path.addEllipse(0, 0, size, size)
    painter.setClipPath(path)
    x = (scaled.width() - size) // 2
    y = (scaled.height() - size) // 2
    painter.drawPixmap(-x, -y, scaled)
    painter.end()
    return result
