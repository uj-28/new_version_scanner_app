from __future__ import annotations

import html
from io import BytesIO
import json
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

from .config import PREWARM_TTL_HOURS, UNIVERSE_SOURCES
from .data import expand_universes, get_effective_history_period, get_refresh_status, parse_uploaded_symbol_files, prefetch_price_history
from .models import ScanConfig
from .scanner import cache_scan_results, scan_universes

LOGO_PATH = Path(__file__).resolve().parent / "assets" / "stock-scanner-logo.svg"


def render_brand_block() -> None:
    if LOGO_PATH.exists():
        st.image(str(LOGO_PATH), width=120)
    st.markdown(
        """
        <div style="margin-top: -0.25rem; margin-bottom: 0.6rem;">
            <div style="font-size: 1.2rem; font-weight: 800; color: #20344f; line-height: 1.1;">Stock Scanner</div>
            <div style="font-size: 0.82rem; color: #506a84; margin-top: 0.15rem;">Scan trends faster with your branded dashboard.</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def get_history_period_start(period: str, today: datetime.date) -> datetime.date:
    days_by_period = {
        "6mo": 182,
        "1y": 365,
        "2y": 365 * 2,
        "5y": 365 * 5,
    }
    return today - timedelta(days=days_by_period.get(period, 365))


def get_result_scope_key(config: ScanConfig) -> str:
    payload = {
        "selected_universes": config.selected_universes,
        "custom_symbols": config.custom_symbols,
        "timeframe": config.timeframe,
        "date_mode": config.date_mode,
        "start_date": config.start_date,
        "end_date": config.end_date,
        "history_period": config.history_period,
    }
    return json.dumps(payload, sort_keys=True)


def get_visible_result_columns(config: ScanConfig, result_frame: pd.DataFrame) -> list[str]:
    columns = ["Symbol", "Close"]
    if "EMA" in config.selected_indicators and "EMA" in result_frame.columns:
        columns.append("EMA")
        if "Latest Candle Date" in result_frame.columns:
            columns.append("Latest Candle Date")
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


def apply_cross_filter(result_frame: pd.DataFrame, cross_filter: str, cross_direction: str) -> pd.DataFrame:
    if result_frame.empty:
        return result_frame
    working = result_frame.copy()

    if "Days Since Cross" in working.columns:
        filter_value = str(cross_filter).strip()
        if filter_value:
            try:
                target_days = int(filter_value)
                working = working[working["Days Since Cross"].fillna(-1).astype(int) == target_days]
            except ValueError:
                pass

    direction_value = str(cross_direction).strip()
    if direction_value and direction_value != "All":
        if direction_value == "Upward" and "Fresh Cross" in working.columns:
            working = working[working["Fresh Cross"].astype(str).str.contains("Upward Cross On", case=False, na=False)]
        elif direction_value == "Downward" and "Fresh Cross" in working.columns:
            working = working[working["Fresh Cross"].astype(str).str.contains("Downward Cross On", case=False, na=False)]
        elif direction_value == "All Upward Cross" and "Close" in working.columns and "EMA" in working.columns:
            has_cross = working["Days Since Cross"].notna() if "Days Since Cross" in working.columns else pd.Series(True, index=working.index)
            working = working[has_cross & (working["Close"].astype(float) > working["EMA"].astype(float))]
        elif direction_value == "All Downward Cross" and "Close" in working.columns and "EMA" in working.columns:
            has_cross = working["Days Since Cross"].notna() if "Days Since Cross" in working.columns else pd.Series(True, index=working.index)
            working = working[has_cross & (working["Close"].astype(float) <= working["EMA"].astype(float))]

    return working


def build_excel_export(result_frame: pd.DataFrame, notes_text: str) -> bytes:
    output = BytesIO()
    notes_frame = pd.DataFrame({"Notes": [notes_text.strip() or ""]})
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        notes_frame.to_excel(writer, sheet_name="Notes", index=False)
        result_frame.to_excel(writer, sheet_name="Scanner Data", index=False)
    output.seek(0)
    return output.getvalue()


def render_result_table(result_frame: pd.DataFrame) -> None:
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

    table_height = 730
    table_scroll_height = 620

    table_html = f"""
    <div style="width: 100%; padding-bottom: 6px; box-sizing: border-box;">
        <div id="table-count" style="
            margin: 0 0 10px 2px;
            color: #58738f;
            font-size: 14px;
            font-family: Arial, sans-serif;
            font-weight: 600;
        "></div>
        <div style="width: 100%; max-height: {table_scroll_height}px; overflow: auto; border: 1px solid #000; box-sizing: border-box;">
            <table id="scanner-table" style="width: 100%; min-width: 980px; border-collapse: collapse; border-spacing: 0; table-layout: auto; margin: 0;">
                <thead id="scanner-head"></thead>
                <tbody id="scanner-body"></tbody>
            </table>
            <div style="height: 8px; background: #dbe8f4; border-top: 1px solid #000;"></div>
        </div>
        <div style="height: 6px;"></div>
    </div>
    <script>
    const columns = {columns_json};
    const allRows = {rows_json};
    let sortColumn = null;
    let sortDirection = "desc";

    const head = document.getElementById("scanner-head");
    const body = document.getElementById("scanner-body");
    const count = document.getElementById("table-count");
    const compactColumns = new Set(["Close", "EMA", "Days Since Cross", "RSI"]);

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
                        padding: 5px 10px;
                        text-align: center;
                        vertical-align: middle;
                        font-size: 15px;
                        font-weight: 600;
                        font-family: Arial, sans-serif;
                        ${{
                            column === "Symbol"
                                ? "white-space: nowrap; min-width: 220px; padding-left: 14px; padding-right: 14px;"
                                : compactColumns.has(column)
                                    ? "white-space: nowrap; min-width: 92px;"
                                    : "word-break: break-word; overflow-wrap: anywhere;"
                        }}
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
                        position: sticky;
                        top: 0;
                        z-index: 3;
                        background: #a9c4e2;
                        color: #000;
                        border-top: 1px solid #000;
                        border-right: 1px solid #000;
                        border-bottom: 2px solid #000;
                        border-left: 1px solid #000;
                        box-shadow: inset 0 1px 0 #000, inset 0 -1px 0 #000;
                        padding: 4px 8px;
                        text-align: center;
                        vertical-align: middle;
                        font-size: 17px;
                        font-weight: 700;
                        font-family: Arial, sans-serif;
                        ${{
                            column === "Symbol"
                                ? "white-space: nowrap; min-width: 220px; padding-left: 14px; padding-right: 14px;"
                                : compactColumns.has(column)
                                    ? "white-space: nowrap; min-width: 92px;"
                                    : "white-space: normal; word-break: break-word; overflow-wrap: anywhere;"
                        }}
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
                                gap: 4px;
                                width: 100%;
                                flex-wrap: wrap;
                                line-height: 1.05;
                                text-align: center;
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
    components.html(table_html, height=table_height, scrolling=False)


def warm_nifty_750() -> None:
    if st.session_state.get("startup_prewarm_checked"):
        return

    default_config = ScanConfig(
        selected_universes=["Nifty Total Market"],
        custom_symbols=[],
        timeframe="Daily",
        date_mode="History period",
        start_date=(datetime.now().date() - timedelta(days=365 * 5)).isoformat(),
        end_date=datetime.now().date().isoformat(),
        selected_indicators=[],
        ema_length=20,
        ema_condition="Close > EMA",
        cross_filter="None",
        cross_direction="All",
        rsi_length=14,
        rsi_condition="RSI >",
        rsi_value=55.0,
        history_period="5y",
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
        symbols = expand_universes(["Nifty Total Market"])
        thread = threading.Thread(
            target=prefetch_price_history,
            args=(symbols, default_config),
            kwargs={"force_refresh": False, "show_progress": False, "status_label": "Nifty Total Market background prewarm"},
            daemon=True,
        )
        thread.start()

    st.session_state["startup_prewarm_checked"] = True


def render_sidebar() -> ScanConfig:
    with st.sidebar:
        metrics_placeholder = st.container()
        st.header("Scanner Settings")
        selected_universes = st.multiselect("Select universes", options=list(UNIVERSE_SOURCES.keys()), default=["Nifty Total Market"])
        timeframe = st.selectbox("Timeframe", options=["Daily", "Weekly", "Monthly"], index=0)
        today = datetime.now().date()
        use_custom_date_range = st.checkbox("Use custom date range", value=False)
        date_mode = "Custom date range" if use_custom_date_range else "History period"
        history_period = "1y"
        start_date = get_history_period_start(history_period, today)
        end_date = today
        if date_mode == "History period":
            history_period = st.selectbox("History period", options=["6mo", "1y", "2y", "5y"], index=1)
            start_date = get_history_period_start(history_period, today)
        else:
            history_period = "5y"
            default_start_date = today - timedelta(days=365 * 5)
            start_date = st.date_input("From date", value=default_start_date, max_value=today)
            end_date = st.date_input("To date", value=today, max_value=today)
            if start_date > end_date:
                start_date, end_date = end_date, start_date
        uploaded_files = st.file_uploader(
            "Upload custom stocks",
            type=["csv", "xlsx", "xls", "pdf"],
            accept_multiple_files=True,
            help="Drag and drop CSV, Excel, or PDF files containing stock symbols.",
        )
        custom_symbols = parse_uploaded_symbol_files(uploaded_files or [])
        selected_indicators = st.multiselect("Indicator filters", options=["EMA", "RSI"], default=["EMA", "RSI"])
        with metrics_placeholder:
            metric_col_1, metric_col_2 = st.columns(2)
            metric_col_1.metric("Stocks In Scope", len(expand_universes(selected_universes, custom_symbols)))
            metric_col_2.metric("Active Filters", len(selected_indicators))
        if custom_symbols:
            st.caption(f"Detected custom stocks: `{len(custom_symbols)}`")

        ema_length = 20
        ema_condition = "Close > EMA"
        cross_filter = ""
        cross_direction = "All"
        rsi_length = 14
        rsi_condition = "RSI >"
        rsi_value = 55.0

        if "EMA" in selected_indicators:
            st.subheader("EMA")
            ema_length = st.number_input("EMA length", min_value=2, max_value=200, value=20, step=1)
            ema_condition = st.selectbox("EMA condition", options=["None", "Close > EMA", "Close < EMA"])
            if ema_condition == "None":
                st.caption("Free scan mode enabled for EMA: all stocks in scope will be returned with EMA values.")

        if "RSI" in selected_indicators:
            st.subheader("RSI")
            rsi_length = st.number_input("RSI length", min_value=2, max_value=50, value=14, step=1)
            rsi_condition = st.selectbox("RSI rule", options=["None", "RSI >", "RSI <"])
            rsi_value = st.slider("RSI value", min_value=1.0, max_value=99.0, value=55.0, step=1.0)
            if rsi_condition == "None":
                st.caption("Free scan mode enabled for RSI: all stocks in scope will be returned with RSI values.")

        st.subheader("Cross Filter")
        cross_filter = st.text_input(
            "Days since cross",
            value="",
            placeholder="Leave blank for all, enter 1 for latest-candle cross",
        )
        cross_direction = st.selectbox(
            "Cross direction",
            options=["All", "Upward", "Downward", "All Upward Cross", "All Downward Cross"],
            index=0,
        )
        st.caption("`1` means the latest available candle is the crossover candle. `2` means the cross happened on the previous candle.")

        st.subheader("Data Range")
        st.caption(f"Scan window: `{start_date.isoformat()}` to `{end_date.isoformat()}`")
        if date_mode == "History period":
            st.caption(f"Quick scan mode using `{history_period}` history.")
        else:
            st.caption("Custom date range mode is active.")
        st.caption("Lower indicator lengths are faster. Higher lengths automatically use more candles and may scan a bit slower.")

    return ScanConfig(
        selected_universes=selected_universes,
        custom_symbols=custom_symbols,
        timeframe=timeframe,
        date_mode=date_mode,
        start_date=start_date.isoformat(),
        end_date=end_date.isoformat(),
        selected_indicators=selected_indicators,
        ema_length=int(ema_length),
        ema_condition=ema_condition,
        cross_filter=cross_filter,
        cross_direction=cross_direction,
        rsi_length=int(rsi_length),
        rsi_condition=rsi_condition,
        rsi_value=float(rsi_value),
        history_period=history_period,
    )


def render_main_page() -> None:
    st.markdown(
        """
        <div style="padding-top: 0; margin-top: -0.7rem; margin-bottom: 0.28rem; text-align: center;">
            <h1 style="margin: 0; color: #20344f;">Stock Scanner</h1>
        </div>
        """,
        unsafe_allow_html=True,
    )
    st.markdown(
        """
        <style>
        .scan-status-compact {
            margin: 0.2rem 0 0.45rem 0;
            padding: 0.55rem 0.85rem;
            border: 1px solid #b7cee6;
            border-radius: 0.75rem;
            background: #d9e8f8;
            color: #274766;
            font-size: 0.94rem;
            font-weight: 500;
            line-height: 1.25;
        }
        .qualified-counter {
            display: inline-flex;
            align-items: center;
            gap: 0.55rem;
            margin: 0 0 0.2rem 0;
            padding: 0.45rem 0.8rem;
            border: 1px solid #9cbce0;
            border-radius: 0.85rem;
            background: #f5f9fe;
        }
        .qualified-counter-label {
            color: #1d3956;
            font-size: 0.82rem;
            font-weight: 700;
            letter-spacing: 0.01em;
        }
        .qualified-counter-value {
            color: #204d7a;
            font-size: 0.95rem;
            font-weight: 800;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

    warm_nifty_750()
    config = render_sidebar()
    universe_symbols = expand_universes(config.selected_universes, config.custom_symbols)
    refresh_status = get_refresh_status()
    status_text = refresh_status.get("status", "unknown")
    scope_text = refresh_status.get("scope", "cache")
    completed = refresh_status.get("completed", 0)
    total = refresh_status.get("total", 0)
    updated_at = refresh_status.get("updated_at", "-")

    action_col_1, action_col_download, action_spacer, action_col_2, action_col_3, action_col_4 = st.columns([1, 1.05, 1.2, 0.9, 0.9, 1.1])
    run_scan = action_col_1.button("Run Scan", type="primary", use_container_width=True)
    background_refresh = action_col_2.button("Refresh", use_container_width=True)
    use_saved_cache = action_col_3.button("Use Save Data", use_container_width=True)
    cache_results_top = action_col_4.button("Save Current Data", use_container_width=True)
    current_config_key = config.scan_cache_key()
    current_scope_key = get_result_scope_key(config)

    if "scan_result" not in st.session_state:
        st.session_state["scan_result"] = pd.DataFrame()
        st.session_state["scan_status"] = "No scan yet"
        st.session_state["scan_result_key"] = None
        st.session_state["scan_result_scope_key"] = None

    if st.session_state.get("scan_result_scope_key") != current_scope_key:
        st.session_state["scan_result"] = pd.DataFrame()
        st.session_state["scan_status"] = "Settings changed. Run Scan or Use Saved Cache for this selection."
        st.session_state["scan_result_key"] = current_config_key
        st.session_state["scan_result_scope_key"] = current_scope_key

    if run_scan:
        result_frame, status = scan_universes(config, use_disk_cache=False)
        st.session_state["scan_result"] = result_frame
        st.session_state["scan_status"] = status
        st.session_state["scan_result_key"] = current_config_key
        st.session_state["scan_result_scope_key"] = current_scope_key

    if use_saved_cache:
        result_frame, status = scan_universes(config, use_disk_cache=True)
        st.session_state["scan_result"] = result_frame
        st.session_state["scan_status"] = status
        st.session_state["scan_result_key"] = current_config_key
        st.session_state["scan_result_scope_key"] = current_scope_key

    if background_refresh:
        symbols = expand_universes(config.selected_universes, config.custom_symbols)
        thread = threading.Thread(
            target=prefetch_price_history,
            args=(symbols, config),
            kwargs={"force_refresh": True, "show_progress": False, "status_label": ", ".join(config.selected_universes)},
            daemon=True,
        )
        thread.start()
        st.session_state["scan_status"] = "Background refresh started. You can keep using the app while local data updates."

    info_col, notes_col, info_spacer = st.columns([0.7, 0.95, 6.35])
    with info_col:
        with st.popover("Info"):
            st.markdown("**Features**")
            st.write("Scan supported stock universes such as NIFTY 50, 100, 500, 750, BANKNIFTY, SENSEX, MID, SMALL, JUNIOR, and IT.")
            st.write("Use `History period` for the normal quick scan flow, or enable `Use custom date range` when you want specific dates.")
            st.write("Add custom stocks by uploading CSV, Excel, or PDF files containing symbols.")
            st.write("Use EMA and RSI filters with flexible `None` mode when you want to show values without filtering by that indicator.")
            st.write("Track crossover details using `Latest Candle Date`, `Last Cross Date`, `Days Since Cross`, and the cross status remark.")
            st.write("Filter crosses using the `Days since cross` input and the separate `Cross direction` selector for upward or downward results.")
            st.write("Use local cache, saved scan results, refresh mode, and Excel export with notes for faster repeat workflows.")
            st.write(f"Current cache status: `{status_text}` | scope: `{scope_text}` | progress: `{completed}/{total}` | updated: `{updated_at}`")
    with notes_col:
        with st.popover("Notes"):
            st.text_area(
                "Notes for Export",
                key="download_notes",
                placeholder="Type notes here...",
                height=180,
            )

    result_frame = st.session_state["scan_result"]
    if not result_frame.empty:
        result_frame = apply_cross_filter(result_frame, config.cross_filter, config.cross_direction)
        export_frame = result_frame.copy()
        export_data = build_excel_export(export_frame, str(st.session_state.get("download_notes", "")))
        action_col_download.download_button(
            "Download Excel",
            data=export_data,
            file_name=f"scanner_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            use_container_width=True,
        )
    st.markdown(
        f'<div class="scan-status-compact">{html.escape(str(st.session_state["scan_status"]))}</div>',
        unsafe_allow_html=True,
    )

    if cache_results_top and not result_frame.empty:
        cache_scan_results(config, result_frame)
        st.success("Current result saved to disk cache.")
    elif cache_results_top:
        st.warning("Run a scan first before saving cache results.")

    if not result_frame.empty:
        visible_columns = get_visible_result_columns(config, result_frame)
        display_frame = result_frame[visible_columns]
        st.markdown(
            f"""
            <div class="qualified-counter">
                <span class="qualified-counter-label">Qualified Stocks</span>
                <span class="qualified-counter-value">{len(display_frame)}</span>
            </div>
            """,
            unsafe_allow_html=True,
        )
        render_result_table(display_frame)
    else:
        st.warning("No stocks matched the current filter set yet. Try a broader universe or fewer filters.")
