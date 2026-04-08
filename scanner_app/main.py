from __future__ import annotations

from pathlib import Path

import streamlit as st

from .theme import inject_app_theme
from .ui import render_main_page

LOGO_PATH = Path(__file__).resolve().parent / "assets" / "stock-scanner-logo.svg"


def main() -> None:
    page_icon = str(LOGO_PATH) if LOGO_PATH.exists() else "📈"
    st.set_page_config(page_title="Stock Scanner", page_icon=page_icon, layout="wide")
    inject_app_theme()
    render_main_page()
