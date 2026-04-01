from __future__ import annotations

import html
import json
import math
import time
import threading
from dataclasses import dataclass
from datetime import datetime
from io import StringIO
import hashlib
from pathlib import Path
from typing import Any

import pandas as pd
import requests
import streamlit as st
import streamlit.components.v1 as components
import yfinance as yf


APP_DIR = Path(__file__).resolve().parent
CACHE_DIR = APP_DIR / ".cache"
SCAN_CACHE_DIR = CACHE_DIR / "scans"
UNIVERSE_CACHE_DIR = CACHE_DIR / "universes"
PRICE_CACHE_DIR = CACHE_DIR / "prices"
STATUS_CACHE_FILE = CACHE_DIR / "refresh_status.json"

BATCH_SIZE = 25
PRICE_CACHE_TTL_MINUTES = 30
PREWARM_TTL_HOURS = 6

for directory in (CACHE_DIR, SCAN_CACHE_DIR, UNIVERSE_CACHE_DIR, PRICE_CACHE_DIR):
    directory.mkdir(parents=True, exist_ok=True)


UNIVERSE_SOURCES = {
    "NIFTY 50": {
        "source": "csv",
        "urls": [
            "https://www.niftyindices.com/IndexConstituent/ind_nifty50list.csv",
            "https://nsearchives.nseindia.com/content/indices/ind_nifty50list.csv",
        ],
        "min_count": 40,
    },
    "NIFTY 100": {
        "source": "csv",
        "urls": [
            "https://www.niftyindices.com/IndexConstituent/ind_nifty100list.csv",
            "https://nsearchives.nseindia.com/content/indices/ind_nifty100list.csv",
        ],
        "min_count": 80,
    },
    "NIFTY 500": {
        "source": "csv",
        "urls": [
            "https://www.niftyindices.com/IndexConstituent/ind_nifty500list.csv",
            "https://nsearchives.nseindia.com/content/indices/ind_nifty500list.csv",
        ],
        "min_count": 400,
    },
    "NIFTY 750": {
        "source": "csv",
        "urls": [
            "https://nsearchives.nseindia.com/content/indices/ind_niftytotalmarket_list.csv",
            "https://www.niftyindices.com/IndexConstituent/ind_niftytotalmarket_list.csv",
        ],
        "min_count": 700,
    },
    "BANKNIFTY": {
        "source": "csv",
        "urls": [
            "https://www.niftyindices.com/IndexConstituent/ind_niftybanklist.csv",
            "https://nsearchives.nseindia.com/content/indices/ind_niftybanklist.csv",
        ],
        "min_count": 12,
    },
    "MID": {
        "source": "csv",
        "urls": [
            "https://www.niftyindices.com/IndexConstituent/ind_niftymidcap100list.csv",
            "https://nsearchives.nseindia.com/content/indices/ind_niftymidcap100list.csv",
        ],
        "min_count": 80,
    },
    "SMALL": {
        "source": "csv",
        "urls": [
            "https://www.niftyindices.com/IndexConstituent/ind_niftysmallcap100list.csv",
            "https://nsearchives.nseindia.com/content/indices/ind_niftysmallcap100list.csv",
        ],
        "min_count": 80,
    },
    "JUNIOR": {
        "source": "csv",
        "urls": [
            "https://www.niftyindices.com/IndexConstituent/ind_niftynext50list.csv",
            "https://nsearchives.nseindia.com/content/indices/ind_niftynext50list.csv",
        ],
        "min_count": 40,
    },
    "IT": {
        "source": "csv",
        "urls": [
            "https://www.niftyindices.com/IndexConstituent/ind_niftyitlist.csv",
            "https://nsearchives.nseindia.com/content/indices/ind_niftyitlist.csv",
        ],
        "min_count": 8,
    },
    "SENSEX": {
        "source": "html",
        "url": "https://en.wikipedia.org/wiki/BSE_SENSEX",
        "min_count": 25,
    },
}

DEFAULT_SYMBOL_FALLBACKS = {
    "NIFTY 50": ["RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "INFY.NS", "ICICIBANK.NS"],
    "NIFTY 100": ["RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "INFY.NS", "SBIN.NS"],
    "NIFTY 500": ["RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "INFY.NS", "SBIN.NS"],
    "NIFTY 750": ["RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "INFY.NS", "SBIN.NS"],
    "BANKNIFTY": ["HDFCBANK.NS", "ICICIBANK.NS", "KOTAKBANK.NS", "SBIN.NS", "AXISBANK.NS"],
    "MID": ["BSE.NS", "POLYCAB.NS", "MUTHOOTFIN.NS", "INDHOTEL.NS", "MPHASIS.NS"],
    "SMALL": ["CDSL.NS", "IEX.NS", "BLS.NS", "IDFCFIRSTB.NS", "FSL.NS"],
    "JUNIOR": ["ADANIENT.NS", "DIVISLAB.NS", "HAL.NS", "PIDILITIND.NS", "DABUR.NS"],
    "IT": ["TCS.NS", "INFY.NS", "HCLTECH.NS", "WIPRO.NS", "TECHM.NS"],
    "SENSEX": ["RELIANCE.BO", "TCS.BO", "HDFCBANK.BO", "INFY.BO", "ICICIBANK.BO"],
}

PERIOD_TRADING_DAYS = {
    "6mo": 130,
    "1y": 260,
    "2y": 520,
    "5y": 1300,
}


@dataclass
class ScanConfig:
    selected_universes: list[str]
    selected_indicators: list[str]
    ema_length: int
    ema_condition: str
    rsi_length: int
    rsi_condition: str
    rsi_value: float
    history_period: str

    def cache_key(self) -> str:
        payload = json.dumps(self.__dict__, sort_keys=True)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def normalize_symbol(symbol: Any, exchange_suffix: str = ".NS") -> str | None:
    if pd.isna(symbol):
        return None
    cleaned = str(symbol).strip().upper()
    if not cleaned:
        return None
    cleaned = cleaned.replace("&", "%26")
    if "." not in cleaned:
        cleaned = f"{cleaned}{exchange_suffix}"
    return cleaned


def read_cached_json(path: Path, max_age_hours: int) -> Any | None:
    if not path.exists():
        return None
    age_seconds = time.time() - path.stat().st_mtime
    if age_seconds > max_age_hours * 3600:
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def write_cached_json(path: Path, payload: Any) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=True, indent=2), encoding="utf-8")


def get_required_candles(config: ScanConfig) -> int:
    ema_requirement = max(config.ema_length * 3, config.ema_length + 100)
    indicator_requirement = max(ema_requirement, config.rsi_length + 50)
    return max(indicator_requirement, 300)


def get_effective_history_period(config: ScanConfig) -> str:
    requested_days = get_required_candles(config)
    selected_period_days = PERIOD_TRADING_DAYS.get(config.history_period, 260)

    if selected_period_days >= requested_days:
        return config.history_period

    for period, trading_days in PERIOD_TRADING_DAYS.items():
        if trading_days >= requested_days:
            return period
    return "5y"


def get_price_cache_file(symbol: str, period: str, required_candles: int) -> Path:
    safe_symbol = symbol.replace(".", "_")
    return PRICE_CACHE_DIR / f"{safe_symbol}_{period}_{required_candles}.parquet"


def is_price_cache_fresh(cache_file: Path, ttl_minutes: int = PRICE_CACHE_TTL_MINUTES) -> bool:
    if not cache_file.exists():
        return False
    age_seconds = time.time() - cache_file.stat().st_mtime
    return age_seconds <= ttl_minutes * 60


def load_cached_price_history(symbol: str, period: str, required_candles: int) -> pd.DataFrame:
    cache_file = get_price_cache_file(symbol, period, required_candles)
    if not cache_file.exists():
        return pd.DataFrame()
    try:
        return pd.read_parquet(cache_file)
    except Exception:
        return pd.DataFrame()


def save_cached_price_history(symbol: str, period: str, required_candles: int, frame: pd.DataFrame) -> None:
    if frame.empty:
        return
    cache_file = get_price_cache_file(symbol, period, required_candles)
    frame.to_parquet(cache_file, index=True)


def update_refresh_status(**kwargs: Any) -> None:
    current_status = read_cached_json(STATUS_CACHE_FILE, max_age_hours=24 * 30) or {}
    current_status.update(kwargs)
    current_status["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    write_cached_json(STATUS_CACHE_FILE, current_status)


def get_refresh_status() -> dict[str, Any]:
    return read_cached_json(STATUS_CACHE_FILE, max_age_hours=24 * 30) or {}


@st.cache_data(show_spinner=False, ttl=60 * 60 * 6)
def get_universe_symbols(universe_name: str) -> list[str]:
    cache_file = UNIVERSE_CACHE_DIR / f"{universe_name.lower().replace(' ', '_')}_v2.json"
    config = UNIVERSE_SOURCES[universe_name]
    min_count = config.get("min_count", 1)
    cached = read_cached_json(cache_file, max_age_hours=24)
    if cached and len(cached) >= min_count:
        return cached

    symbols: list[str] = []

    try:
        if config["source"] == "csv":
            for url in config.get("urls", []):
                try:
                    response = requests.get(
                        url,
                        timeout=30,
                        headers={"User-Agent": "Mozilla/5.0"},
                    )
                    response.raise_for_status()
                    frame = pd.read_csv(StringIO(response.text))
                    symbol_column = next(
                        (column for column in frame.columns if str(column).strip().lower() == "symbol"),
                        frame.columns[0],
                    )
                    symbols = [
                        normalized
                        for normalized in frame[symbol_column].map(lambda value: normalize_symbol(value, ".NS"))
                        if normalized
                    ]
                    if len(symbols) >= min_count:
                        break
                except Exception:
                    symbols = []
        elif config["source"] == "html":
            tables = pd.read_html(config["url"])
            sensex_table = next(
                (
                    table
                    for table in tables
                    if any(str(col).lower().strip() in {"symbol", "ticker symbol"} for col in table.columns)
                ),
                None,
            )
            if sensex_table is not None:
                symbol_column = next(
                    col for col in sensex_table.columns if str(col).lower().strip() in {"symbol", "ticker symbol"}
                )
                symbols = [
                    normalized
                    for normalized in sensex_table[symbol_column].map(lambda value: normalize_symbol(value, ".BO"))
                    if normalized
                ]
    except Exception:
        symbols = []

    if len(symbols) < min_count:
        symbols = DEFAULT_SYMBOL_FALLBACKS[universe_name]

    symbols = sorted(set(symbols))
    write_cached_json(cache_file, symbols)
    return symbols


def normalize_downloaded_frame(frame: pd.DataFrame, required_candles: int) -> pd.DataFrame:
    if frame.empty:
        return frame
    normalized = frame.copy()
    if isinstance(normalized.columns, pd.MultiIndex):
        normalized.columns = normalized.columns.get_level_values(0)
    normalized = normalized.dropna(how="all")
    return normalized.tail(max(required_candles, 120))


def download_price_batch(symbols: list[str], period: str, required_candles: int) -> dict[str, pd.DataFrame]:
    if not symbols:
        return {}

    downloaded = yf.download(
        tickers=symbols,
        period=period,
        interval="1d",
        auto_adjust=False,
        progress=False,
        threads=True,
        group_by="ticker",
    )
    if downloaded.empty:
        return {}

    frames: dict[str, pd.DataFrame] = {}
    for symbol in symbols:
        if isinstance(downloaded.columns, pd.MultiIndex):
            if symbol not in downloaded.columns.get_level_values(0):
                continue
            symbol_frame = downloaded[symbol]
        else:
            if len(symbols) != 1:
                continue
            symbol_frame = downloaded

        normalized = normalize_downloaded_frame(symbol_frame, required_candles)
        if not normalized.empty:
            frames[symbol] = normalized
    return frames


def prefetch_price_history(
    symbols: list[str],
    config: ScanConfig,
    force_refresh: bool = False,
    show_progress: bool = True,
    status_label: str | None = None,
) -> dict[str, int]:
    effective_period = get_effective_history_period(config)
    required_candles = get_required_candles(config)
    stale_or_missing: list[str] = []

    for symbol in symbols:
        cache_file = get_price_cache_file(symbol, effective_period, required_candles)
        if force_refresh or not is_price_cache_fresh(cache_file):
            stale_or_missing.append(symbol)

    downloaded_count = 0
    cached_count = len(symbols) - len(stale_or_missing)

    progress = None
    if show_progress and stale_or_missing:
        progress = st.progress(0.0, text=f"Refreshing market data for {len(stale_or_missing)} stocks...")

    if stale_or_missing:
        update_refresh_status(
            status="running",
            scope=status_label or ", ".join(config.selected_universes),
            total=len(stale_or_missing),
            completed=0,
        )

    for start in range(0, len(stale_or_missing), BATCH_SIZE):
        batch = stale_or_missing[start:start + BATCH_SIZE]
        batch_frames = download_price_batch(batch, effective_period, required_candles)
        for symbol, frame in batch_frames.items():
            save_cached_price_history(symbol, effective_period, required_candles, frame)
        downloaded_count += len(batch_frames)

        if progress is not None:
            progress.progress(
                min((start + len(batch)) / len(stale_or_missing), 1.0),
                text=f"Refreshing batch {start // BATCH_SIZE + 1}: {min(start + len(batch), len(stale_or_missing))}/{len(stale_or_missing)}",
            )
        update_refresh_status(
            status="running",
            scope=status_label or ", ".join(config.selected_universes),
            total=len(stale_or_missing),
            completed=min(start + len(batch), len(stale_or_missing)),
        )

    if progress is not None:
        progress.empty()

    final_status = "complete" if stale_or_missing else "ready"
    update_refresh_status(
        status=final_status,
        scope=status_label or ", ".join(config.selected_universes),
        total=len(stale_or_missing),
        completed=len(stale_or_missing),
        downloaded=downloaded_count,
        cached=cached_count,
    )

    return {
        "downloaded": downloaded_count,
        "cached": cached_count,
        "missing_or_stale": len(stale_or_missing),
    }


def get_price_history(symbol: str, config: ScanConfig) -> pd.DataFrame:
    effective_period = get_effective_history_period(config)
    required_candles = get_required_candles(config)
    frame = load_cached_price_history(symbol, effective_period, required_candles)
    if not frame.empty:
        return frame

    batch_frames = download_price_batch([symbol], effective_period, required_candles)
    frame = batch_frames.get(symbol, pd.DataFrame())
    if not frame.empty:
        save_cached_price_history(symbol, effective_period, required_candles, frame)
    return frame


def calculate_rsi(close: pd.Series, period: int) -> pd.Series:
    delta = close.diff()
    gains = delta.clip(lower=0.0)
    losses = -delta.clip(upper=0.0)
    avg_gain = gains.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    avg_loss = losses.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0, math.nan)
    return 100 - (100 / (1 + rs))


def calculate_ema_tradingview(close: pd.Series, period: int) -> pd.Series:
    alpha = 2.0 / (period + 1.0)
    ema = pd.Series(index=close.index, dtype="float64")

    if close.empty:
        return ema

    first_valid_index = close.first_valid_index()
    if first_valid_index is None:
        return ema

    first_position = close.index.get_loc(first_valid_index)
    ema.iloc[first_position] = float(close.iloc[first_position])

    for position in range(first_position + 1, len(close)):
        current_close = close.iloc[position]
        previous_ema = ema.iloc[position - 1]
        if pd.isna(current_close):
            ema.iloc[position] = previous_ema
        else:
            ema.iloc[position] = alpha * float(current_close) + (1.0 - alpha) * float(previous_ema)

    return ema


def calculate_atr(frame: pd.DataFrame, period: int) -> pd.Series:
    high_low = frame["High"] - frame["Low"]
    high_close = (frame["High"] - frame["Close"].shift()).abs()
    low_close = (frame["Low"] - frame["Close"].shift()).abs()
    true_range = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
    return true_range.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()


def apply_indicators(frame: pd.DataFrame, config: ScanConfig) -> pd.DataFrame:
    enriched = frame.copy()
    enriched["EMA"] = calculate_ema_tradingview(enriched["Close"], config.ema_length)
    enriched["RSI"] = calculate_rsi(enriched["Close"], config.rsi_length)
    return enriched


def row_matches_filters(latest: pd.Series, config: ScanConfig) -> bool:
    matches = True

    if "EMA" in config.selected_indicators:
        if config.ema_condition == "Close > EMA":
            matches &= latest["Close"] > latest["EMA"]
        else:
            matches &= latest["Close"] < latest["EMA"]

    if "RSI" in config.selected_indicators:
        if config.rsi_condition == "RSI >":
            matches &= latest["RSI"] > config.rsi_value
        else:
            matches &= latest["RSI"] < config.rsi_value

    return bool(matches)


def scan_symbol(symbol: str, config: ScanConfig) -> dict[str, Any] | None:
    required_candles = get_required_candles(config)
    frame = get_price_history(symbol, config)
    if frame.empty or len(frame) < required_candles:
        return None

    enriched = apply_indicators(frame, config)
    latest = enriched.iloc[-1]
    required_columns = ["Close"]
    if "EMA" in config.selected_indicators:
        required_columns.append("EMA")
    if "RSI" in config.selected_indicators:
        required_columns.append("RSI")
    if latest[required_columns].isna().any():
        return None

    if not row_matches_filters(latest, config):
        return None

    previous_close = enriched["Close"].iloc[-2] if len(enriched) > 1 else latest["Close"]
    change_pct = ((latest["Close"] - previous_close) / previous_close) * 100 if previous_close else 0.0

    return {
        "Symbol": symbol,
        "Close": round(float(latest["Close"]), 2),
        "Change %": round(float(change_pct), 2),
        "EMA": round(float(latest["EMA"]), 2),
        "RSI": round(float(latest["RSI"]), 2),
        "Updated": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


def expand_universes(selected_universes: list[str]) -> list[str]:
    symbols: set[str] = set()
    for universe_name in selected_universes:
        symbols.update(get_universe_symbols(universe_name))
    return sorted(symbols)


def scan_universes(config: ScanConfig, use_disk_cache: bool = True) -> tuple[pd.DataFrame, str]:
    cache_key = config.cache_key()
    cache_file = SCAN_CACHE_DIR / f"{cache_key}.json"

    if use_disk_cache:
        cached = read_cached_json(cache_file, max_age_hours=6)
        if cached:
            return pd.DataFrame(cached), "Loaded from saved cache"

    symbols = expand_universes(config.selected_universes)
    results: list[dict[str, Any]] = []

    if not symbols:
        return pd.DataFrame(), "No symbols found for the selected universe"

    refresh_summary = prefetch_price_history(symbols, config, force_refresh=False, show_progress=True)

    progress = st.progress(0.0, text=f"Scanning {len(symbols)} stocks...")
    for index, symbol in enumerate(symbols, start=1):
        result = scan_symbol(symbol, config)
        if result:
            results.append(result)
        progress.progress(index / len(symbols), text=f"Scanning {index}/{len(symbols)}: {symbol}")
    progress.empty()

    result_frame = pd.DataFrame(results).sort_values(by=["RSI", "Change %"], ascending=[False, False]) if results else pd.DataFrame()
    if use_disk_cache:
        write_cached_json(cache_file, result_frame.to_dict(orient="records"))
    return result_frame, (
        f"Fresh scan completed | reused local cache: {refresh_summary['cached']} | refreshed: {refresh_summary['downloaded']}"
    )


def cache_scan_results(config: ScanConfig, result_frame: pd.DataFrame) -> None:
    cache_file = SCAN_CACHE_DIR / f"{config.cache_key()}.json"
    write_cached_json(cache_file, result_frame.to_dict(orient="records"))


def get_visible_result_columns(config: ScanConfig, result_frame: pd.DataFrame) -> list[str]:
    columns = ["Symbol", "Close", "Change %"]

    if "EMA" in config.selected_indicators and "EMA" in result_frame.columns:
        columns.append("EMA")

    if "RSI" in config.selected_indicators and "RSI" in result_frame.columns:
        columns.append("RSI")

    if "Updated" in result_frame.columns:
        columns.append("Updated")

    return columns


def style_result_table(result_frame: pd.DataFrame) -> Any:
    numeric_columns = [column for column in ["Close", "Change %", "EMA", "RSI"] if column in result_frame.columns]
    column_widths = {
        "Symbol": "20%",
        "Close": "16%",
        "Change %": "15%",
        "EMA": "16%",
        "RSI": "12%",
        "Updated": "11%",
    }

    styler = result_frame.style
    styler = styler.format(
        {
            column: "{:,.2f}" if column != "RSI" else "{:.2f}"
            for column in numeric_columns
        },
        na_rep="",
    )
    styler = styler.set_table_styles(
        [
            {
                "selector": "table",
                "props": [
                    ("width", "100%"),
                    ("min-width", "100%"),
                    ("border-collapse", "collapse"),
                    ("border-spacing", "0"),
                    ("table-layout", "fixed"),
                    ("margin", "0"),
                ],
            },
            {
                "selector": "thead th",
                "props": [
                    ("background-color", "#a9c4e2"),
                    ("color", "#000000"),
                    ("font-weight", "700"),
                    ("font-size", "16px"),
                    ("border", "1px solid #000000"),
                    ("outline", "none"),
                    ("text-align", "center"),
                    ("vertical-align", "middle"),
                    ("padding", "8px 10px"),
                    ("margin", "0"),
                ],
            },
            {
                "selector": "tbody td",
                "props": [
                    ("border", "1px solid #000000"),
                    ("background-color", "#dbe8f4"),
                    ("color", "#000000"),
                    ("outline", "none"),
                    ("text-align", "center"),
                    ("vertical-align", "middle"),
                    ("padding", "8px 10px"),
                    ("margin", "0"),
                ],
            },
            {
                "selector": "tbody tr:hover td",
                "props": [("background-color", "#d1e1f0")],
            },
            {
                "selector": "th, td",
                "props": [
                    ("border-collapse", "collapse"),
                    ("box-shadow", "none"),
                ],
            },
        ]
    )
    styler = styler.set_properties(**{"font-family": "Calibri, Arial, sans-serif", "font-size": "19px"})

    if numeric_columns:
        styler = styler.set_properties(subset=numeric_columns, **{"text-align": "center", "font-weight": "600"})

    if "Symbol" in result_frame.columns:
        styler = styler.set_properties(subset=["Symbol"], **{"font-weight": "600", "text-align": "center"})

    if "Updated" in result_frame.columns:
        styler = styler.set_properties(subset=["Updated"], **{"text-align": "center"})

    for column in result_frame.columns:
        width = column_widths.get(column, "14%")
        styler = styler.set_properties(subset=[column], **{"width": width})

    return styler


def render_result_table(result_frame: pd.DataFrame) -> None:
    column_widths = {
        "Symbol": "20%",
        "Close": "16%",
        "Change %": "15%",
        "EMA": "16%",
        "RSI": "12%",
        "Updated": "11%",
    }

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
        <table style="
            width: 100%;
            border-collapse: collapse;
            border-spacing: 0;
            table-layout: fixed;
            margin: 0;
        ">
            <thead>
                <tr>{headers_html}</tr>
            </thead>
            <tbody>
                {''.join(rows_html)}
            </tbody>
        </table>
    </div>
    """
    row_count = max(len(result_frame), 1)
    table_height = min(max(140 + row_count * 48, 220), 900)
    components.html(
        table_html,
        height=table_height,
        scrolling=True,
    )


def apply_table_filters(result_frame: pd.DataFrame, visible_columns: list[str]) -> pd.DataFrame:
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

    ascending = sort_order == "Ascending"
    na_position = "last"
    return result_frame.sort_values(by=sort_by, ascending=ascending, na_position=na_position, kind="stable")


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
        selected_universes = st.multiselect(
            "Select universes",
            options=list(UNIVERSE_SOURCES.keys()),
            default=["NIFTY 750"],
        )
        selected_indicators = st.multiselect(
            "Indicator filters",
            options=["EMA", "RSI"],
            default=["EMA", "RSI"],
        )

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


def inject_app_theme() -> None:
    st.markdown(
        """
        <style>
        .stApp::before {
            content: "";
            position: fixed;
            inset: 0;
            pointer-events: none;
            z-index: 0;
            background:
                radial-gradient(circle at 12% 18%, rgba(255,255,255,0.95) 0 2px, transparent 3px),
                radial-gradient(circle at 28% 9%, rgba(255,255,255,0.75) 0 1.5px, transparent 3px),
                radial-gradient(circle at 44% 22%, rgba(255,255,255,0.85) 0 2px, transparent 3px),
                radial-gradient(circle at 63% 14%, rgba(255,255,255,0.8) 0 1.8px, transparent 3px),
                radial-gradient(circle at 79% 8%, rgba(255,255,255,0.85) 0 2px, transparent 3px),
                radial-gradient(circle at 90% 21%, rgba(255,255,255,0.7) 0 1.5px, transparent 3px),
                radial-gradient(circle at 86% 68%, rgba(255,255,255,0.85) 0 2px, transparent 3px),
                radial-gradient(circle at 18% 74%, rgba(255,255,255,0.8) 0 1.8px, transparent 3px),
                radial-gradient(circle at 37% 88%, rgba(255,255,255,0.75) 0 1.5px, transparent 3px),
                radial-gradient(circle at 67% 84%, rgba(255,255,255,0.8) 0 2px, transparent 3px),
                radial-gradient(circle at 84% 38%, rgba(182, 214, 244, 0.95) 0 72px, rgba(133, 175, 220, 0.75) 73px 108px, transparent 109px),
                radial-gradient(circle at 18% 82%, rgba(223, 239, 255, 0.9) 0 44px, rgba(174, 204, 233, 0.7) 45px 68px, transparent 69px),
                radial-gradient(circle at 70% 30%, rgba(207, 228, 249, 0.95) 0 30px, rgba(157, 190, 225, 0.65) 31px 48px, transparent 49px);
            opacity: 0.9;
        }

        .stApp::after {
            content: "✦     ✧      🚀      ✦           🪐       ✧      🚀      ✦";
            position: fixed;
            left: 0;
            right: 0;
            top: 90px;
            font-size: 30px;
            letter-spacing: 34px;
            text-align: center;
            opacity: 0.18;
            pointer-events: none;
            z-index: 0;
            white-space: nowrap;
        }

        .stApp {
            background: linear-gradient(180deg, #e8f1fb 0%, #dce9f7 100%);
        }

        [data-testid="stAppViewContainer"] {
            background: linear-gradient(180deg, #e8f1fb 0%, #dce9f7 100%);
        }

        [data-testid="stAppViewContainer"] > .main,
        [data-testid="stSidebar"],
        [data-testid="stHeader"] {
            position: relative;
            z-index: 1;
        }

        [data-testid="stHeader"] {
            background: rgba(0, 0, 0, 0);
        }

        [data-testid="stSidebar"] {
            background: linear-gradient(180deg, #d5e5f6 0%, #c7dbef 100%);
            border-right: 1px solid #a8bfd8;
        }

        .block-container {
            padding-top: 0.35rem;
            padding-bottom: 2rem;
        }

        div[data-testid="stMetric"] {
            background: rgba(255, 255, 255, 0.5);
            border: 1px solid #b4c9df;
            border-radius: 10px;
            padding: 0.15rem 0.35rem;
            min-height: 50px;
        }

        div[data-testid="stMetricLabel"] {
            font-size: 0.62rem;
        }

        div[data-testid="stMetricValue"] {
            font-size: 0.82rem;
        }

        div[data-testid="stPopover"] > div > button {
            border-radius: 10px;
            border: 1px solid #b3c8dd;
            background: rgba(255, 255, 255, 0.85);
            color: #1e3550;
            font-weight: 600;
            min-height: 36px;
            padding: 0.25rem 0.8rem;
        }

        div[data-testid="stInfo"] {
            background: #d9e8f7;
            border: 1px solid #afc6de;
            color: #17324d;
            border-radius: 10px;
        }

        div[data-testid="stTextInput"] input,
        div[data-testid="stNumberInput"] input,
        div[data-testid="stSelectbox"] div[data-baseweb="select"],
        div[data-testid="stMultiSelect"] div[data-baseweb="select"] {
            background: #eef4fb !important;
            border: 1px solid #b7cce0 !important;
            border-radius: 10px !important;
        }

        div[data-testid="stButton"] > button,
        div[data-testid="stDownloadButton"] > button {
            border-radius: 10px;
            border: 1px solid #b3c8dd;
            background: #ffffff;
            color: #1e3550;
            font-weight: 500;
            padding-top: 0.35rem;
            padding-bottom: 0.35rem;
            min-height: 38px;
        }

        div[data-testid="stButton"] > button[kind="primary"] {
            background: #7eaed9;
            color: white;
            border-color: #7eaed9;
        }

        .sort-download-align {
            margin-top: 1.7rem;
        }

        span[data-baseweb="tag"] {
            background-color: #7eaed9 !important;
            color: #ffffff !important;
            border-radius: 8px !important;
            border: 1px solid #6a98c2 !important;
        }

        span[data-baseweb="tag"] svg {
            color: #ffffff !important;
        }

        h1, h2, h3 {
            color: #20344f;
        }

        p, label, .stCaption {
            color: #334e68;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def main() -> None:
    st.set_page_config(page_title="Multi-Universe Stock Scanner", page_icon="📈", layout="wide")
    inject_app_theme()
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
        cache_spacer, cache_col_2, cache_right_spacer = st.columns([1.35, 1.6, 0.8])

        visible_columns = get_visible_result_columns(config, result_frame)
        display_frame = result_frame[visible_columns]
        filtered_frame = apply_table_filters(display_frame, visible_columns)
        csv_data = result_frame.to_csv(index=False).encode("utf-8")
        sorted_frame = apply_table_sorting(filtered_frame, visible_columns, csv_data=csv_data)
        st.caption(f"Showing `{len(sorted_frame)}` of `{len(display_frame)}` rows")
        render_result_table(sorted_frame)
    else:
        st.warning("No stocks matched the current filter set yet. Try a broader universe or fewer filters.")


if __name__ == "__main__":
    main()
