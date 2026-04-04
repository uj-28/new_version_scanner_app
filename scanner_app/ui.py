from __future__ import annotations

import html
import json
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
    columns = ["Symbol", "Close"]
    if "EMA" in config.selected_indicators and "EMA" in result_frame.columns:
        columns.append("EMA")
        if "Last Cross Date" in result_frame.columns:
            columns.append("Last Cross Date")
        if "Days Since Cross" in result_frame.columns:
            columns.append("Days Since Cross")
        if "Fresh Cross" in result_frame.columns:
            columns.append("Fresh Cross")
    if "RSI" in config.selected_indicators and "RSI" in result_frame.columns:
        columns.append("RSI")
    if "Updated" in result_frame.columns:
        columns.append("Updated")
    return columns


def render_result_table(result_frame: pd.DataFrame) -> None:
    column_widths = {
        "Symbol": "18%",
        "Close": "13%",
        "Change %": "15%",
        "EMA": "13%",
        "Last Cross Date": "16%",
        "Days Since Cross": "14%",
        "Fresh Cross": "11%",
        "RSI": "10%",
        "Updated": "16%",
    }

    def format_value(column: str, value: Any) -> str:
        if pd.isna(value):
            return ""
        if column in {"Close", "Change %", "EMA", "RSI"}:
            return f"{float(value):,.2f}"
        if column == "Days Since Cross":
            return str(int(value))
        return str(value)

    columns = list(result_frame.columns)
    rows = [{column: format_value(column, row[column]) for column in columns} for _, row in result_frame.iterrows()]
    columns_json = json.dumps(columns)
    rows_json = json.dumps(rows)
    widths_json = json.dumps({column: column_widths.get(column, "14%") for column in columns})

    table_html = f"""
    <div style="width: 100%;">
        <div id="table-count" style="
            margin: 0 0 10px 2px;
            color: #58738f;
            font-size: 14px;
            font-family: Arial, sans-serif;
            font-weight: 600;
        "></div>
        <div style="width: 100%; overflow-x: auto;">
            <table id="scanner-table" style="width: 100%; border-collapse: collapse; border-spacing: 0; table-layout: fixed; margin: 0;">
                <thead id="scanner-head"></thead>
                <tbody id="scanner-body"></tbody>
            </table>
        </div>
    </div>
    <script>
    const columns = {columns_json};
    const allRows = {rows_json};
    const columnWidths = {widths_json};
    let sortColumn = null;
    let sortDirection = "desc";

    const head = document.getElementById("scanner-head");
    const body = document.getElementById("scanner-body");
    const count = document.getElementById("table-count");

    function sortIcon(column) {{
        if (sortColumn !== column) return "▾";
        return sortDirection === "asc" ? "▴" : "▾";
    }}

    function applyState() {{
        let visibleRows = [...allRows];

        if (sortColumn) {{
            visibleRows = [...visibleRows].sort((left, right) => {{
                const leftValue = String(left[sortColumn] ?? "");
                const rightValue = String(right[sortColumn] ?? "");
                const leftNumber = Number(leftValue.replace(/,/g, ""));
                const rightNumber = Number(rightValue.replace(/,/g, ""));
                const numericCompare = !Number.isNaN(leftNumber) && !Number.isNaN(rightNumber);
                const compare = numericCompare
                    ? leftNumber - rightNumber
                    : leftValue.localeCompare(rightValue, undefined, {{ numeric: true, sensitivity: "base" }});
                return sortDirection === "asc" ? compare : -compare;
            }});
        }}

        count.textContent = `Showing ${{visibleRows.length}} of ${{allRows.length}} rows`;
        body.innerHTML = visibleRows.map((row) => `
            <tr>
                ${{columns.map((column) => `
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
                    ">${{row[column] ?? ""}}</td>
                `).join("")}}
            </tr>
        `).join("");

        renderHead();
    }}

    function renderHead() {{
        head.innerHTML = `
            <tr>
                ${{columns.map((column) => `
                    <th style="
                        width: ${{columnWidths[column]}};
                        background: #a9c4e2;
                        color: #000;
                        border: 1px solid #000;
                        padding: 6px 8px;
                        text-align: center;
                        vertical-align: middle;
                        font-size: 15px;
                        font-weight: 700;
                        font-family: Arial, sans-serif;
                        white-space: nowrap;
                    ">
                        <button
                            type="button"
                            data-column="${{column}}"
                            class="sort-button"
                            style="
                                all: unset;
                                cursor: pointer;
                                display: inline-flex;
                                align-items: center;
                                justify-content: center;
                                gap: 6px;
                                width: 100%;
                            "
                        >
                            <span>${{column}}</span>
                            <span style="font-size: 12px; color: #2e567e;">${{sortIcon(column)}}</span>
                        </button>
                    </th>
                `).join("")}}
            </tr>
        `;

        head.querySelectorAll(".sort-button").forEach((button) => {{
            button.addEventListener("click", () => {{
                const column = button.dataset.column;
                if (sortColumn === column) {{
                    sortDirection = sortDirection === "asc" ? "desc" : "asc";
                }} else {{
                    sortColumn = column;
                    sortDirection = "desc";
                }}
                applyState();
            }});
        }});
    }}

    applyState();
    </script>
    """
    row_count = max(len(result_frame), 1)
    table_height = min(max(180 + row_count * 48, 260), 960)
    components.html(table_html, height=table_height, scrolling=True)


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
        metrics_placeholder = st.container()
        st.header("Scanner Settings")
        selected_universes = st.multiselect("Select universes", options=list(UNIVERSE_SOURCES.keys()), default=["NIFTY 750"])
        selected_indicators = st.multiselect("Indicator filters", options=["EMA", "RSI"], default=["EMA", "RSI"])
        with metrics_placeholder:
            metric_col_1, metric_col_2 = st.columns(2)
            metric_col_1.metric("Stocks In Scope", len(expand_universes(selected_universes or ["NIFTY 750"])))
            metric_col_2.metric("Active Filters", len(selected_indicators))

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

    info_col, info_spacer = st.columns([0.7, 7.3])
    with info_col:
        with st.popover("Info"):
            st.markdown("**Scanner Notes**")
            st.write("Scan NIFTY and SENSEX universes with EMA and RSI filters plus a local OHLC cache for faster rescans.")
            st.write(f"Effective history used for this scan: `{get_effective_history_period(config)}` daily candles")
            st.write(f"Cache refresh: `{status_text}` | scope: `{scope_text}` | progress: `{completed}/{total}` | updated: `{updated_at}`")
            st.write("Use `Run Scan` for a fresh scan, `Use Saved Cache` to instantly load the last stored result, or `Background Refresh` to refill local OHLC data without blocking the app.")
            st.write("Lower indicator lengths are faster. Higher lengths automatically use more candles and may scan a bit slower.")

    action_col_1, action_col_download, action_spacer, action_col_2, action_col_3, action_col_4 = st.columns([1, 1.05, 1.2, 0.9, 0.9, 1.1])
    run_scan = action_col_1.button("Run Scan", type="primary", use_container_width=True)
    background_refresh = action_col_2.button("Refresh", use_container_width=True)
    use_saved_cache = action_col_3.button("Use Save Data", use_container_width=True)
    cache_results_top = action_col_4.button("Save Current Data", use_container_width=True)
    current_config_key = config.cache_key()

    if "scan_result" not in st.session_state:
        st.session_state["scan_result"] = pd.DataFrame()
        st.session_state["scan_status"] = "No scan yet"
        st.session_state["scan_result_key"] = None

    if st.session_state.get("scan_result_key") != current_config_key:
        st.session_state["scan_result"] = pd.DataFrame()
        st.session_state["scan_status"] = "Settings changed. Run Scan or Use Saved Cache for this selection."
        st.session_state["scan_result_key"] = current_config_key

    if run_scan:
        result_frame, status = scan_universes(config, use_disk_cache=False)
        st.session_state["scan_result"] = result_frame
        st.session_state["scan_status"] = status
        st.session_state["scan_result_key"] = current_config_key

    if use_saved_cache:
        result_frame, status = scan_universes(config, use_disk_cache=True)
        st.session_state["scan_result"] = result_frame
        st.session_state["scan_status"] = status
        st.session_state["scan_result_key"] = current_config_key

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
    if not result_frame.empty:
        csv_data = result_frame.to_csv(index=False).encode("utf-8")
        action_col_download.download_button(
            "Download CSV",
            data=csv_data,
            file_name=f"scanner_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv",
            mime="text/csv",
            use_container_width=True,
        )
    st.info(st.session_state["scan_status"])

    if cache_results_top and not result_frame.empty:
        cache_scan_results(config, result_frame)
        st.success("Current result saved to disk cache.")
    elif cache_results_top:
        st.warning("Run a scan first before saving cache results.")

    if not result_frame.empty:
        visible_columns = get_visible_result_columns(config, result_frame)
        display_frame = result_frame[visible_columns]
        render_result_table(display_frame)
    else:
        st.warning("No stocks matched the current filter set yet. Try a broader universe or fewer filters.")
