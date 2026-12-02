"""The APK's monochrome design system, expressed as Qt style sheets.

Tokens are copied straight from MainActivity.kt so the .exe and the APK look
like the same product:

    ArcBlack   #050505   window background
    ArcSurface #111111   cards
    ArcRaised  #191919   raised cards / inputs / chips
    ArcWhite   #F7F7F7   primary text and primary buttons
    ArcMuted   #B0B0B0   secondary text
    ArcSubtle  #777777   tertiary text
"""

from __future__ import annotations

ARC_BLACK = "#050505"
ARC_SURFACE = "#111111"
ARC_RAISED = "#191919"
ARC_WHITE = "#F7F7F7"
ARC_MUTED = "#B0B0B0"
ARC_SUBTLE = "#777777"
ARC_BORDER = "#222222"
ARC_BORDER_SUBTLE = "#2A2A2A"
ARC_BORDER_STRONG = "#2C2C2C"
ARC_ERROR = "#FF5252"
ARC_SUCCESS = "#4CAF50"
ARC_WARNING = "#FFB300"
ARC_CHIP_SELECTED_BG = "#F7F7F7"

RADIUS_CARD = 22
RADIUS_BUTTON = 16
RADIUS_CHIP = 999

FONT_FAMILY = "Roboto"
MONO_FAMILY = "Cascadia Mono, Consolas, 'Courier New', monospace"


def build_stylesheet() -> str:
    return f"""
* {{
    font-family: "{FONT_FAMILY}";
    outline: none;
}}

QMainWindow, QWidget#RootPane {{
    background-color: {ARC_BLACK};
    color: {ARC_WHITE};
}}

QWidget {{
    background-color: transparent;
    color: {ARC_WHITE};
    font-size: 13px;
}}

/* ---------------------------------------------------------- navigation rail */
QFrame#NavRail {{
    background-color: {ARC_SURFACE};
    border: none;
    border-right: 1px solid {ARC_BORDER};
}}

QPushButton#NavButton {{
    background-color: transparent;
    color: {ARC_MUTED};
    border: none;
    border-radius: 16px;
    padding: 8px 4px;
    text-align: center;
    font-size: 12px;
    font-weight: 600;
}}
QPushButton#NavButton:hover {{
    background-color: {ARC_RAISED};
    color: {ARC_WHITE};
}}
QPushButton#NavButton:checked {{
    background-color: {ARC_WHITE};
    color: {ARC_BLACK};
}}
QPushButton#NavButton:disabled {{
    color: {ARC_SUBTLE};
}}

QLabel#NavBrand {{
    color: {ARC_WHITE};
    font-size: 15px;
    font-weight: 700;
}}
QLabel#NavBrandSub {{
    color: {ARC_SUBTLE};
    font-size: 12px;
    font-weight: 500;
}}

/* ------------------------------------------------------------------ surfaces */
QFrame#Card {{
    background-color: {ARC_SURFACE};
    border: 1px solid {ARC_BORDER};
    border-radius: {RADIUS_CARD}px;
}}
QFrame#CardRaised {{
    background-color: {ARC_RAISED};
    border: 1px solid {ARC_BORDER_SUBTLE};
    border-radius: {RADIUS_CARD}px;
}}
QFrame#CardClickable, QFrame#SettingRow {{
    background-color: {ARC_SURFACE};
    border: 1px solid {ARC_BORDER};
    border-radius: 18px;
}}
QFrame#CardClickable:hover, QFrame#SettingRow:hover {{
    border: 1px solid #3A3A3A;
    background-color: #151515;
}}
QFrame#CardSelected {{
    background-color: {ARC_RAISED};
    border: 1px solid {ARC_WHITE};
    border-radius: 18px;
}}
QFrame#LogBox {{
    background-color: #070707;
    border: 1px solid {ARC_BORDER_SUBTLE};
    border-radius: 14px;
}}
QFrame#ErrorBanner {{
    background-color: {ARC_SURFACE};
    border: 1px solid {ARC_BORDER_STRONG};
    border-radius: 16px;
}}
QFrame#InputShell {{
    background-color: {ARC_RAISED};
    border: 1px solid {ARC_BORDER_SUBTLE};
    border-radius: 14px;
}}
QFrame#InputShell:focus-within {{
    border: 1px solid #4A4A4A;
}}
QFrame#Divider {{
    background-color: {ARC_BORDER};
    border: none;
    max-height: 1px;
    min-height: 1px;
}}

QLabel#ScreenTitle {{
    color: {ARC_WHITE};
    font-size: 24px;
    font-weight: 700;
}}
QLabel#ScreenSubtitle {{
    color: {ARC_MUTED};
    font-size: 13px;
    font-weight: 400;
}}
QLabel#SectionHeader {{
    color: {ARC_WHITE};
    font-size: 15px;
    font-weight: 600;
}}
QLabel#Meta {{
    color: {ARC_MUTED};
    font-size: 12px;
    font-weight: 400;
}}
QLabel#MetaDim {{
    color: {ARC_SUBTLE};
    font-size: 12px;
    font-weight: 400;
}}
QLabel#Badge {{
    color: {ARC_MUTED};
    font-size: 12px;
    font-weight: 600;
}}
QLabel#LogText {{
    color: {ARC_MUTED};
    font-family: {MONO_FAMILY};
    font-size: 12px;
}}
QLabel#LogStep {{
    color: {ARC_WHITE};
    font-family: {MONO_FAMILY};
    font-size: 12px;
}}
QLabel#ErrorText {{
    color: {ARC_ERROR};
    font-size: 12px;
    font-weight: 600;
}}
QLabel#SuccessText {{
    color: {ARC_SUCCESS};
    font-size: 12px;
    font-weight: 600;
}}

/* -------------------------------------------------------------------- inputs */
QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QComboBox {{
    background-color: {ARC_RAISED};
    color: {ARC_WHITE};
    border: 1px solid #2B2B2B;
    border-radius: 12px;
    padding: 11px 13px;
    selection-background-color: {ARC_WHITE};
    selection-color: {ARC_BLACK};
    font-size: 13px;
}}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QSpinBox:focus, QComboBox:focus {{
    border: 1px solid #4A4A4A;
}}
QLineEdit:disabled, QComboBox:disabled {{
    color: {ARC_SUBTLE};
    background-color: #141414;
}}
QPlainTextEdit, QTextEdit {{
    font-family: {MONO_FAMILY};
    font-size: 12px;
}}

QComboBox::drop-down {{
    border: none;
    width: 26px;
}}
QComboBox::down-arrow {{
    image: none;
    border-left: 4px solid transparent;
    border-right: 4px solid transparent;
    border-top: 5px solid {ARC_MUTED};
    margin-right: 10px;
}}
QComboBox QAbstractItemView {{
    background-color: {ARC_SURFACE};
    color: {ARC_WHITE};
    border: 1px solid {ARC_BORDER_STRONG};
    border-radius: 10px;
    padding: 6px;
    selection-background-color: {ARC_RAISED};
    selection-color: {ARC_WHITE};
    outline: none;
}}

/* ------------------------------------------------------------------- buttons */
QPushButton {{
    background-color: {ARC_RAISED};
    color: {ARC_WHITE};
    border: 1px solid {ARC_BORDER_STRONG};
    border-radius: {RADIUS_BUTTON}px;
    padding: 10px 16px;
    font-size: 13px;
    font-weight: 600;
}}
QPushButton:hover {{ background-color: #202020; }}
QPushButton:pressed {{ background-color: #161616; }}
QPushButton:disabled {{ color: {ARC_SUBTLE}; background-color: #131313; border-color: {ARC_BORDER}; }}

QPushButton#Primary {{
    background-color: {ARC_WHITE};
    color: {ARC_BLACK};
    border: none;
    border-radius: 15px;
    padding: 13px 18px;
    font-size: 13px;
    font-weight: 700;
}}
QPushButton#Primary:hover {{ background-color: #FFFFFF; }}
QPushButton#Primary:pressed {{ background-color: #DDDDDD; }}
QPushButton#Primary:disabled {{ background-color: #2A2A2A; color: {ARC_SUBTLE}; }}

QPushButton#Outlined {{
    background-color: transparent;
    color: {ARC_WHITE};
    border: 1px solid {ARC_BORDER_SUBTLE};
    border-radius: 15px;
    padding: 13px 18px;
    font-size: 13px;
    font-weight: 600;
}}
QPushButton#Outlined:hover {{ background-color: #151515; border-color: #3E3E3E; }}
QPushButton#Outlined:pressed {{ background-color: #1E1E1E; }}
QPushButton#Outlined:disabled {{ color: {ARC_SUBTLE}; border-color: #1B1B1B; background-color: transparent; }}

QPushButton#InputTag {{
    background-color: #222222;
    color: {ARC_MUTED};
    border: 1px solid #303030;
    border-radius: 9px;
    padding: 5px 10px;
    font-size: 12px;
    font-weight: 600;
}}
QPushButton#InputTag:hover {{ color: {ARC_WHITE}; background-color: #2B2B2B; border-color: #424242; }}

QPushButton#Ghost {{
    background-color: transparent;
    color: {ARC_MUTED};
    border: none;
    padding: 6px 10px;
    font-size: 12px;
    font-weight: 600;
}}
QPushButton#Ghost:hover {{ color: {ARC_WHITE}; background-color: {ARC_RAISED}; }}

QPushButton#Chip {{
    background-color: {ARC_RAISED};
    color: {ARC_MUTED};
    border: 1px solid {ARC_BORDER_STRONG};
    border-radius: {RADIUS_CHIP}px;
    padding: 7px 15px;
    font-size: 12px;
    font-weight: 500;
}}
QPushButton#Chip:hover {{ color: {ARC_WHITE}; border-color: #3A3A3A; }}
QPushButton#Chip:checked {{
    background-color: {ARC_CHIP_SELECTED_BG};
    color: {ARC_BLACK};
    border-color: {ARC_CHIP_SELECTED_BG};
    font-weight: 600;
}}

/* ------------------------------------------------------------------ progress */
QProgressBar {{
    background-color: #262626;
    border: none;
    border-radius: 4px;
    max-height: 8px;
    min-height: 8px;
    text-align: center;
    color: transparent;
}}
QProgressBar::chunk {{
    background-color: {ARC_WHITE};
    border-radius: 4px;
}}
QProgressBar#Failed::chunk {{ background-color: {ARC_ERROR}; }}
QProgressBar:indeterminate {{ color: transparent; }}

/* --------------------------------------------------------------------- lists */
QScrollArea {{ border: none; background-color: transparent; }}
QListWidget {{
    background-color: transparent;
    border: none;
    outline: none;
}}
QListWidget::item {{ background-color: transparent; }}

QScrollBar:vertical {{
    background: transparent;
    width: 9px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: #2E2E2E;
    border-radius: 4px;
    min-height: 32px;
}}
QScrollBar::handle:vertical:hover {{ background: #454444; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
QScrollBar:horizontal {{ background: transparent; height: 9px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: #2E2E2E; border-radius: 4px; min-width: 32px; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{ background: transparent; }}

/* -------------------------------------------------------------------- dialogs */
QDialog {{
    background-color: {ARC_SURFACE};
    color: {ARC_WHITE};
    border: 1px solid {ARC_BORDER_SUBTLE};
}}
QMessageBox, QFileDialog, QInputDialog {{
    background-color: {ARC_SURFACE};
}}
QMessageBox QLabel {{ color: {ARC_WHITE}; font-size: 13px; }}
QTabWidget::pane {{
    border: 1px solid {ARC_BORDER_SUBTLE};
    border-radius: 14px;
    background-color: {ARC_SURFACE};
    padding: 8px;
}}
QTabBar::tab {{
    background-color: {ARC_RAISED};
    color: {ARC_MUTED};
    border: 1px solid {ARC_BORDER};
    border-radius: 12px;
    padding: 7px 14px;
    margin-right: 6px;
    font-size: 12px;
    font-weight: 600;
}}
QTabBar::tab:selected {{
    background-color: {ARC_WHITE};
    color: {ARC_BLACK};
    border-color: {ARC_WHITE};
}}
QTabBar::tab:hover:!selected {{
    color: {ARC_WHITE};
    border-color: #3A3A3A;
}}
QRadioButton {{
    color: {ARC_WHITE};
    spacing: 8px;
}}
QRadioButton::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 8px;
    border: 1px solid {ARC_MUTED};
    background: {ARC_RAISED};
}}
QRadioButton::indicator:checked {{
    background: {ARC_WHITE};
    border: 4px solid {ARC_BLACK};
}}
QToolTip {{
    background-color: {ARC_RAISED};
    color: {ARC_WHITE};
    border: 1px solid {ARC_BORDER_SUBTLE};
    padding: 5px 8px;
    border-radius: 8px;
}}
QSlider::groove:horizontal {{
    height: 4px;
    background: #2A2A2A;
    border-radius: 2px;
}}
QSlider::sub-page:horizontal {{
    background: {ARC_WHITE};
    border-radius: 2px;
}}
QSlider::handle:horizontal {{
    width: 14px;
    height: 14px;
    margin: -5px 0;
    border-radius: 7px;
    background: {ARC_WHITE};
}}
"""
