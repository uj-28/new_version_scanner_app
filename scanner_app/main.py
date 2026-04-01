from __future__ import annotations

import streamlit as st

from .theme import inject_app_theme
from .ui import render_main_page


def main() -> None:
    st.set_page_config(page_title="Multi-Universe Stock Scanner", page_icon="📈", layout="wide")
    inject_app_theme()
    render_main_page()
