"""Centralized dark studio workstation palette & QSS for Korg Pa600 Set Builder."""

from __future__ import annotations

from pathlib import Path

_ASSETS_DIR = Path(__file__).resolve().parent / "assets"
_ARROW_UP_URL = (_ASSETS_DIR / "arrow_up.svg").as_posix()
_ARROW_DOWN_URL = (_ASSETS_DIR / "arrow_down.svg").as_posix()


STUDIO_QSS = """
QMainWindow, QDialog {
    background-color: #2A2E35;
    color: #E5E7EB;
    font-family: "Segoe UI", "Tahoma", sans-serif;
    font-size: 13px;
}

QWidget {
    color: #E5E7EB;
    font-family: "Segoe UI", "Tahoma", sans-serif;
}

QFrame#studioHeader {
    background-color: #2B2F36;
    border-bottom: 1px solid #3A3F47;
}

QFrame#studioFooter {
    background-color: #1E2126;
    border-top: 1px solid #3A3F47;
}

QPushButton, QToolButton {
    background-color: #323741;
    color: #E5E7EB;
    border: 1px solid #454B57;
    border-radius: 5px;
    padding: 5px 12px;
    font-weight: 600;
}

QPushButton:hover, QToolButton:hover {
    background-color: #3B414D;
    border-color: #565E6C;
}

QPushButton:pressed, QToolButton:pressed {
    background-color: #282C34;
}

QPushButton:disabled, QToolButton:disabled {
    background-color: #25282F;
    color: #6B7280;
    border-color: #323741;
}

QPushButton#primaryBuildBtn {
    background-color: #0F766E;
    border: 1px solid #14B8A6;
    color: #FFFFFF;
    font-weight: 700;
    padding: 6px 16px;
}

QPushButton#primaryBuildBtn:hover {
    background-color: #0D9488;
}

QPushButton#primaryBuildBtn:disabled {
    background-color: #2C353B;
    border-color: #3A434A;
    color: #6B7280;
}

QPushButton#dangerBtn {
    background-color: #991B1B;
    border: 1px solid #DC2626;
    color: #FEE2E2;
    font-weight: 700;
    padding: 6px 12px;
}

QPushButton#dangerBtn:hover {
    background-color: #B91C1C;
}

QPushButton#accentBtn {
    background-color: #0369A1;
    border: 1px solid #0EA5E9;
    color: #FFFFFF;
    font-weight: 700;
    padding: 5px 12px;
}

QPushButton#accentBtn:hover {
    background-color: #0284C7;
}

QPushButton#stsPill {
    background-color: #23262B;
    color: #9CA3AF;
    border: 1px solid #3A3F47;
    border-radius: 4px;
    padding: 4px 10px;
    font-size: 12px;
    font-weight: 700;
}

QPushButton#stsPill:hover {
    background-color: #2E333B;
    color: #E5E7EB;
}

QPushButton#stsPill:checked {
    background-color: #006E96;
    color: #FFFFFF;
    border-color: #0EA5E9;
}

QTabWidget::pane {
    border: 1px solid #3A3F47;
    background-color: #2D323A;
    border-radius: 4px;
    top: -1px;
}

QTabBar::tab {
    background-color: #1E2126;
    color: #9CA3AF;
    border: 1px solid #3A3F47;
    border-bottom: none;
    padding: 7px 16px;
    margin-left: 3px;
    border-top-left-radius: 5px;
    border-top-right-radius: 5px;
    font-weight: 600;
}

QTabBar::tab:hover {
    background-color: #2B2F36;
    color: #E5E7EB;
}

QTabBar::tab:selected {
    background-color: #2B2F36;
    color: #FFFFFF;
    border-top: 2px solid #006E96;
}

QToolButton#tabCloseBtn {
    background-color: transparent;
    border: none;
    border-radius: 3px;
    color: #6B7280;
    font-size: 14px;
    font-weight: 700;
    padding: 0px;
    margin: 0px 2px 0px 4px;
    min-width: 18px;
    max-width: 18px;
    min-height: 18px;
    max-height: 18px;
}

QToolButton#tabCloseBtn:hover {
    background-color: #3A3F47;
    color: #F3F4F6;
}

QToolButton#tabCloseBtn:pressed {
    background-color: #4B5563;
    color: #FFFFFF;
}

QLineEdit, QComboBox, QSpinBox {
    background-color: #1E2126;
    color: #E5E7EB;
    border: 1px solid #3A3F47;
    border-radius: 4px;
    padding: 5px 8px;
}

QLineEdit:focus, QComboBox:focus, QSpinBox:focus {
    border-color: #0284C7;
}

QSpinBox::up-button, QSpinBox::down-button {
    subcontrol-origin: border;
    background-color: #2B2F36;
    border-left: 1px solid #3A3F47;
    width: 18px;
}

QSpinBox::up-button {
    subcontrol-position: top right;
    border-bottom: 1px solid #3A3F47;
    border-top-right-radius: 3px;
}

QSpinBox::down-button {
    subcontrol-position: bottom right;
    border-bottom-right-radius: 3px;
}

QSpinBox::up-button:hover, QSpinBox::down-button:hover {
    background-color: #383E48;
}

QSpinBox::up-arrow {
    image: url("__ARROW_UP__");
    width: 9px;
    height: 9px;
}

QSpinBox::down-arrow {
    image: url("__ARROW_DOWN__");
    width: 9px;
    height: 9px;
}

QComboBox::drop-down {
    border: none;
    width: 20px;
}

QComboBox QAbstractItemView {
    background-color: #2B2F36;
    color: #E5E7EB;
    border: 1px solid #3A3F47;
    selection-background-color: #006E96;
    selection-color: #FFFFFF;
}

QMenu {
    background-color: #2B2F36;
    color: #E5E7EB;
    border: 1px solid #454B57;
    padding: 4px;
}

QMenu::item {
    padding: 6px 22px 6px 12px;
    border-radius: 3px;
}

QMenu::item:selected {
    background-color: #006E96;
    color: #FFFFFF;
}

QScrollBar:vertical {
    background: #1E2126;
    width: 8px;
    margin: 0;
}

QScrollBar::handle:vertical {
    background: #454B57;
    border-radius: 4px;
    min-height: 24px;
}

QScrollBar::handle:vertical:hover {
    background: #5A6270;
}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}

QToolTip {
    background-color: #1E2126;
    color: #E5E7EB;
    border: 1px solid #454B57;
    padding: 4px 8px;
}
""".replace("__ARROW_UP__", _ARROW_UP_URL).replace("__ARROW_DOWN__", _ARROW_DOWN_URL)


def ram_bar_qss(chunk_color: str) -> str:
    """Return dark-studio QSS for the 96 MiB PCM RAM progress bar."""
    return (
        "QProgressBar {"
        "  border: 1px solid #3A3F47; border-radius: 5px;"
        "  background-color: #1E2126; color: #F9FAFB;"
        "  text-align: center; font-weight: 700; font-size: 12px;"
        "}"
        f"QProgressBar::chunk {{ background-color: {chunk_color}; border-radius: 4px; }}"
    )


def rtl_text(text: str) -> str:
    """Wrap text in a Unicode Right-to-Left Isolate only when the active UI language is RTL."""
    from .i18n import bidi_text

    return bidi_text(text)


def ltr_token(text: str) -> str:
    """Wrap an LTR token (e.g. '.SET', '128 BPM') in a Unicode LRI isolate only in RTL UI."""
    from .i18n import ltr_token as _ltr_token

    return _ltr_token(text)


def loading_bar_qss() -> str:
    """Return dark-studio QSS for the async set-loading progress bar."""
    return (
        "QProgressBar {"
        "  border: 1px solid #3A3F47; border-radius: 4px;"
        "  background-color: #1E2126; color: #E5E7EB;"
        "  text-align: center; font-weight: 600;"
        "}"
        "QProgressBar::chunk { background-color: #0F766E; border-radius: 3px; }"
    )
