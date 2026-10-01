"""Qt-rendered desktop theme. Layouts, not fixed control widths, size the UI."""
import sys
from pathlib import Path

from PySide6.QtGui import QColor, QFont, QPalette

ACCENT = "#147d70"
INK = "#23302e"
MUTED = "#6d7976"

STYLESHEET = """
QMainWindow, QDialog { background: #f5f7f6; }
QWidget { color: #23302e; font-size: 13px; }
QLabel { background: transparent; }
QLabel[role="muted"] { color: #6d7976; }
QLabel[role="eyebrow"] { color: #87918f; font-size: 10px; font-weight: 600; }
QLabel[role="title"] { font-size: 28px; font-weight: 600; }
QLabel[role="brand"] { font-size: 23px; font-weight: 600; }
QLabel[role="section"] { font-size: 15px; font-weight: 600; }
QLabel[role="metric"] { font-size: 30px; font-weight: 600; }
QLabel[role="error"] { color: #ab423b; }
QFrame#sidebar { background: #103f38; border-right: 1px solid #123c35; }
QFrame#sidebarBrand {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #e1eee5, stop:1 #c8ded0);
    border-bottom: 1px solid #b8d2c2;
}
QFrame#sidebarFooter { background: transparent; border-top: 1px solid #2a594f; }
QFrame#sidebar QLabel { color: #f2faf6; }
QFrame#sidebar QLabel[role="muted"] { color: #b8d6cc; }
QFrame#sidebar QLabel[role="eyebrow"] { color: #9fc5b8; }
QFrame#sidebar QLabel[role="sidebarCaption"] { color: #a5c4b9; font-size: 10px; font-weight: 400; }
QFrame#sidebarBrand QLabel[role="brand"] { color: #173f34; }
QFrame#sidebarBrand QLabel[role="muted"] { color: #466b5e; }
QFrame#sidebarSectionRule { background: #356258; border: 0; }
QFrame[role="card"] { background: #ffffff; border: 1px solid #e3e9e6; border-radius: 12px; }
QPushButton {
    background: #ffffff; border: 1px solid #dce3e0; border-radius: 7px;
    padding: 9px 15px; color: #34433f; font-weight: 500;
}
QPushButton:hover { background: #f0f5f3; border-color: #aabfb7; }
QPushButton:pressed { background: #e0eee8; }
QPushButton:focus { border: 1px solid #147d70; }
QPushButton:disabled { color: #9ba7a2; background: #f3f5f4; border-color: #e4e9e6; }
QPushButton[role="primary"] { background: #147d70; color: white; border-color: #147d70; }
QPushButton[role="primary"]:hover { background: #10695f; }
QPushButton[role="primary"]:pressed { background: #0d594f; }
QPushButton[role="primary"]:focus { border: 1px solid #093e37; }
QPushButton[role="primary"]:disabled { background: #d8e5df; color: #788e84; border-color: #d8e5df; }
QPushButton[role="danger"] { color: #ab423b; }
QPushButton[role="danger"]:hover { background: #fff1ef; border-color: #e4b8b4; }
QPushButton[role="nav"] { background: transparent; color: #e2f0e9; border-color: transparent; text-align: left; padding: 12px 14px; }
QPushButton[role="nav"]:hover { background: #1b5147; color: #ffffff; }
QPushButton[role="nav"]:checked { background: #d9ece3; color: #174f42; border-color: #d9ece3; font-weight: 600; }
QPushButton[role="nav"]:checked:hover { background: #e7f4ee; color: #174f42; }
QPushButton[role="nav"]:pressed { background: #10695f; color: #ffffff; }
QPushButton[role="nav"]:focus { border-color: #9cd5c3; }
QLineEdit, QComboBox, QSpinBox, QDateEdit, QPlainTextEdit, QTextEdit {
    background: #ffffff; border: 1px solid #dce3e0; border-radius: 7px;
    padding: 9px; selection-background-color: #d6eae1; selection-color: #23302e;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDateEdit:focus,
QPlainTextEdit:focus, QTextEdit:focus { border-color: #147d70; }
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled { background: #f3f5f4; color: #99a39f; }
QComboBox { padding-right: 26px; }
QComboBox::drop-down { subcontrol-origin: padding; subcontrol-position: top right; width: 24px; border: 0; }
QComboBox QAbstractItemView { background: white; selection-background-color: #e9f3ee; selection-color: #126c5e; }
QComboBox::down-arrow, QDateEdit::down-arrow { image: url("@ASSETS@/chevron-down.svg"); width: 12px; height: 12px; }
QDateEdit::drop-down { subcontrol-origin: padding; subcontrol-position: top right; width: 26px; border: 0; }
QSpinBox::up-button { subcontrol-origin: border; subcontrol-position: top right; width: 22px; border: 0; }
QSpinBox::down-button { subcontrol-origin: border; subcontrol-position: bottom right; width: 22px; border: 0; }
QSpinBox::up-arrow { image: url("@ASSETS@/chevron-up.svg"); width: 12px; height: 12px; }
QSpinBox::down-arrow { image: url("@ASSETS@/chevron-down.svg"); width: 12px; height: 12px; }
QCheckBox { spacing: 9px; }
QCheckBox::indicator { width: 16px; height: 16px; border: 1px solid #aebeb6; border-radius: 4px; background: white; }
QCheckBox::indicator:hover, QCheckBox::indicator:focus { border-color: #147d70; }
QCheckBox::indicator:checked { background: #147d70; border-color: #147d70; image: url("@ASSETS@/check.svg"); }
QTabWidget::pane { border: 0; }
QTabBar::tab { background: transparent; color: #6d7976; padding: 12px 18px; border-bottom: 2px solid transparent; }
QTabBar::tab:selected { color: #147d70; border-bottom: 2px solid #147d70; }
QTabBar::tab:hover { background: #edf3ef; }
QScrollArea { background: transparent; border: 0; }
QScrollArea > QWidget > QWidget { background: transparent; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 0; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 0; }
QScrollBar::handle { background: #c8d3cd; border-radius: 4px; min-height: 28px; min-width: 28px; }
QScrollBar::handle:hover { background: #a6b8ae; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QTableView#recordsTable { background: white; alternate-background-color: #fafcfb; border: 1px solid #e3e9e6;
    border-radius: 9px; selection-background-color: #e7f2ec; selection-color: #23302e; gridline-color: transparent; }
QTableView#recordsTable::item { padding: 8px; border-bottom: 1px solid #f0f3f1; }
QTableView#recordsTable::item:focus { outline: none; }
QTableView#recordsTable QHeaderView::section { background: #f7f9f8; color: #6d7976; border: 0;
    border-bottom: 1px solid #e3e9e6; padding: 12px 9px; font-size: 12px; font-weight: 600; }
QStatusBar { background: white; border-top: 1px solid #e3e9e6; color: #6d7976; }
QStatusBar::item { border: 0; }
QProgressBar { border: 0; background: #e7eee9; border-radius: 3px; max-height: 5px; }
QProgressBar::chunk { background: #147d70; border-radius: 3px; }
QToolTip { background: #23302e; color: white; border: 0; padding: 6px; }
"""


def apply_theme(app):
    app.setStyle("Fusion")
    font = QFont("Helvetica Neue" if sys.platform == "darwin" else "Segoe UI") if sys.platform in ("darwin", "win32") else QFont(app.font())
    font.setPointSize(10)
    app.setFont(font)
    palette = QPalette()
    for role, color in (
        (QPalette.ColorRole.Window, "#f5f7f6"), (QPalette.ColorRole.WindowText, INK),
        (QPalette.ColorRole.Base, "#ffffff"), (QPalette.ColorRole.AlternateBase, "#fafcfb"),
        (QPalette.ColorRole.Text, INK), (QPalette.ColorRole.ButtonText, INK),
        (QPalette.ColorRole.Button, "#ffffff"), (QPalette.ColorRole.Highlight, "#d6eae1"),
        (QPalette.ColorRole.HighlightedText, INK),
    ):
        palette.setColor(role, QColor(color))
    app.setPalette(palette)
    app.setStyleSheet(STYLESHEET.replace("@ASSETS@", Path(__file__).with_name("assets").as_posix()))
