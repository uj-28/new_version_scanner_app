from __future__ import annotations

import html
import threading
from datetime import datetime
from typing import Any

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

from .config import PREWARM_TTL_HOURS, UNIVERSE_SOURCES
from .data import expand_universes, get_effective_history_period, get_refresh_status, prefetch_price_history
from .models import ScanConfig
from .scanner import cache_scan_results, scan_universes


def get_visible_result_columns(config: ScanConfig, result_frame: pd.DataFrame) -> list[str]:
    columns = ["Symbol", "Close", "Change %"]
    if "EMA" in config.selected_indicators and "EMA" in result_frame.columns:
        columns.append("EMA")
    if "RSI" in config.selected_indicators and "RSI" in result_frame.columns:
        columns.append("RSI")
    if "Updated" in result_frame.columns:
        columns.append("Updated")
    return columns


def render_result_table(result_frame: pd.DataFrame) -> None:
    column_widths = {"Symbol": "20%", "Close": "16%", "Change %": "15%", "EMA": "16%", "RSI": "12%", "Updated": "11%"}

    def format_value(column: str, value: Any) -> str:
        if pd.isna(value):
            return ""
        if column in {"Close", "Change %", "EMA", "RSI"}:
            return f"{float(value):,.2f}"
        return str(value)

    headers_html = "".join(
        f"""
        <th style="
            width: {column_widths.get(column, '14%')};
            background: #a9c4e2;
            color: #000;
            border: 1px solid #000;
            padding: 8px 10px;
            text-align: center;
            vertical-align: middle;
            font-size: 15px;
            font-weight: 700;
            font-family: Arial, sans-serif;
            white-space: nowrap;
        ">{html.escape(column)}</th>
        """
        for column in result_frame.columns
    )

    rows_html = []
    for _, row in result_frame.iterrows():
        cells_html = "".join(
            f"""
            <td style="
                border: 1px solid #000;
                background: #dbe8f4;
                color: #000;
                padding: 8px 10px;
                text-align: center;
                vertical-align: middle;
                font-size: 18px;
                font-weight: 600;
                font-family: Arial, sans-serif;
            ">{html.escape(format_value(column, row[column]))}</td>
            """
            for column in result_frame.columns
        )
        rows_html.append(f"<tr>{cells_html}</tr>")

    table_html = f"""
    <div style="width: 100%; overflow-x: auto;">
        <table style="width: 100%; border-collapse: collapse; border-spacing: 0; table-layout: fixed; margin: 0;">
            <thead><tr>{headers_html}</tr></thead>
            <tbody>{''.join(rows_html)}</tbody>
        </table>
    </div>
    """
    row_count = max(len(result_frame), 1)
    table_height = min(max(140 + row_count * 48, 220), 900)
    components.html(table_html, height=table_height, scrolling=True)


def apply_table_filters(result_frame: pd.DataFrame) -> pd.DataFrame:
    working = result_frame.copy()
    st.markdown("### Table Search")
    symbol_query = st.text_input("Search symbol", placeholder="Type symbol name...", label_visibility="collapsed")
    if symbol_query:
        working = working[working["Symbol"].str.contains(symbol_query.strip(), case=False, na=False)]
    return working


def apply_table_sorting(result_frame: pd.DataFrame, visible_columns: list[str], csv_data: bytes | None = None) -> pd.DataFrame:
    st.markdown("### Sort")
    sort_col_1, sort_col_2, sort_col_3 = st.columns([2, 1, 2.4])
    sort_options = ["None"] + visible_columns
    sort_by = sort_col_1.selectbox("Sort column", options=sort_options, index=0)
    sort_order = sort_col_2.selectbox("Order", options=["Descending", "Ascending"], index=0)
    if csv_data is not None:
        sort_col_3.markdown('<div class="sort-download-align"></div>', unsafe_allow_html=True)
        sort_col_3.download_button(
            "Download CSV",
            data=csv_data,
            file_name=f"scanner_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv",
            mime="text/csv",
            use_container_width=True,
        )
    if sort_by == "None" or sort_by not in result_frame.columns:
        return result_frame
    return result_frame.sort_values(by=sort_by, ascending=(sort_order == "Ascending"), na_position="last", kind="stable")


def warm_nifty_750() -> None:
    if st.session_state.get("startup_prewarm_checked"):
        return

    default_config = ScanConfig(
        selected_universes=["NIFTY 750"],
        selected_indicators=[],
        ema_length=20,
        ema_condition="Close > EMA",
        rsi_length=14,
        rsi_condition="RSI >",
        rsi_value=55.0,
        history_period="2y",
    )
    refresh_status = get_refresh_status()
    if refresh_status.get("status") == "running":
        st.session_state["startup_prewarm_checked"] = True
        return

    last_updated = refresh_status.get("updated_at")
    recently_warmed = False
    if last_updated:
        try:
            last_time = datetime.strptime(last_updated, "%Y-%m-%d %H:%M:%S")
            recently_warmed = (datetime.now() - last_time).total_seconds() < PREWARM_TTL_HOURS * 3600
        except ValueError:
            recently_warmed = False

    if not recently_warmed:
        symbols = expand_universes(["NIFTY 750"])
        thread = threading.Thread(
            target=prefetch_price_history,
            args=(symbols, default_config),
            kwargs={"force_refresh": False, "show_progress": False, "status_label": "NIFTY 750 background prewarm"},
            daemon=True,
        )
        thread.start()

    st.session_state["startup_prewarm_checked"] = True


def render_sidebar() -> ScanConfig:
    with st.sidebar:
        st.header("Scanner Settings")
        selected_universes = st.multiselect("Select universes", options=list(UNIVERSE_SOURCES.keys()), default=["NIFTY 750"])
        selected_indicators = st.multiselect("Indicator filters", options=["EMA", "RSI"], default=["EMA", "RSI"])

        ema_length = 20
        ema_condition = "Close > EMA"
        rsi_length = 14
        rsi_condition = "RSI >"
        rsi_value = 55.0

        if "EMA" in selected_indicators:
            st.subheader("EMA")
            ema_length = st.number_input("EMA length", min_value=2, max_value=200, value=20, step=1)
            ema_condition = st.selectbox("EMA condition", options=["Close > EMA", "Close < EMA"])

        if "RSI" in selected_indicators:
            st.subheader("RSI")
            rsi_length = st.number_input("RSI length", min_value=2, max_value=50, value=14, step=1)
            rsi_condition = st.selectbox("RSI rule", options=["RSI >", "RSI <"])
            rsi_value = st.slider("RSI value", min_value=1.0, max_value=99.0, value=55.0, step=1.0)

        st.subheader("Data Range")
        history_period = st.selectbox("History period", options=["6mo", "1y", "2y"], index=1)
        st.caption("Lower indicator lengths are faster. Higher lengths automatically use more candles and may scan a bit slower.")

    return ScanConfig(
        selected_universes=selected_universes or ["NIFTY 750"],
        selected_indicators=selected_indicators,
        ema_length=int(ema_length),
        ema_condition=ema_condition,
        rsi_length=int(rsi_length),
        rsi_condition=rsi_condition,
        rsi_value=float(rsi_value),
        history_period=history_period,
    )


def render_main_page() -> None:
    st.markdown(
        """
        <h1 style="text-align: center; margin-top: 0rem; margin-bottom: 0.45rem;">
            Multi-Universe Stock Scanner
        </h1>
        """,
        unsafe_allow_html=True,
    )

    warm_nifty_750()
    config = render_sidebar()
    universe_symbols = expand_universes(config.selected_universes)
    refresh_status = get_refresh_status()
    status_text = refresh_status.get("status", "unknown")
    scope_text = refresh_status.get("scope", "cache")
    completed = refresh_status.get("completed", 0)
    total = refresh_status.get("total", 0)
    updated_at = refresh_status.get("updated_at", "-")

    info_col, metric_spacer, metric_1, metric_2 = st.columns([0.7, 5.0, 0.9, 0.9])
    with info_col:
        with st.popover("Info"):
            st.markdown("**Scanner Notes**")
            st.write("Scan NIFTY and SENSEX universes with EMA and RSI filters plus a local OHLC cache for faster rescans.")
            st.write(f"Effective history used for this scan: `{get_effective_history_period(config)}` daily candles")
            st.write(f"Cache refresh: `{status_text}` | scope: `{scope_text}` | progress: `{completed}/{total}` | updated: `{updated_at}`")
            st.write("Use `Run Scan` for a fresh scan, `Use Saved Cache` to instantly load the last stored result, or `Background Refresh` to refill local OHLC data without blocking the app.")
            st.write("Lower indicator lengths are faster. Higher lengths automatically use more candles and may scan a bit slower.")

    metric_1.metric("Stocks In Scope", len(universe_symbols))
    metric_2.metric("Active Filters", len(config.selected_indicators))

    action_col_1, action_col_2, action_col_3, action_col_4, action_col_5 = st.columns([1, 1, 1, 1, 1.5])
    run_scan = action_col_1.button("Run Scan", type="primary", use_container_width=True)
    use_saved_cache = action_col_2.button("Use Saved Cache", use_container_width=True)
    background_refresh = action_col_3.button("Background Refresh", use_container_width=True)
    cache_results_top = action_col_4.button("Cache Results", use_container_width=True)

    if "scan_result" not in st.session_state:
        st.session_state["scan_result"] = pd.DataFrame()
        st.session_state["scan_status"] = "No scan yet"

    if run_scan:
        result_frame, status = scan_universes(config, use_disk_cache=False)
        st.session_state["scan_result"] = result_frame
        st.session_state["scan_status"] = status

    if use_saved_cache:
        result_frame, status = scan_universes(config, use_disk_cache=True)
        st.session_state["scan_result"] = result_frame
        st.session_state["scan_status"] = status

    if background_refresh:
        symbols = expand_universes(config.selected_universes)
        thread = threading.Thread(
            target=prefetch_price_history,
            args=(symbols, config),
            kwargs={"force_refresh": True, "show_progress": False, "status_label": ", ".join(config.selected_universes)},
            daemon=True,
        )
        thread.start()
        st.session_state["scan_status"] = "Background refresh started. You can keep using the app while local data updates."

    result_frame = st.session_state["scan_result"]
    st.info(st.session_state["scan_status"])

    if cache_results_top and not result_frame.empty:
        cache_scan_results(config, result_frame)
        st.success("Current result saved to disk cache.")
    elif cache_results_top:
        st.warning("Run a scan first before saving cache results.")

    if not result_frame.empty:
        visible_columns = get_visible_result_columns(config, result_frame)
        display_frame = result_frame[visible_columns]
        filtered_frame = apply_table_filters(display_frame)
        csv_data = result_frame.to_csv(index=False).encode("utf-8")
        sorted_frame = apply_table_sorting(filtered_frame, visible_columns, csv_data=csv_data)
        st.caption(f"Showing `{len(sorted_frame)}` of `{len(display_frame)}` rows")
        render_result_table(sorted_frame)
    else:
        st.warning("No stocks matched the current filter set yet. Try a broader universe or fewer filters.")
