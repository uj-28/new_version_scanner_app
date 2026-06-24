from __future__ import annotations

import math
from datetime import datetime
from typing import Any

import pandas as pd
import streamlit as st

from .config import SCAN_CACHE_DIR
from .data import (
    expand_universes,
    get_price_history,
    get_required_candles,
    prefetch_price_history,
    read_cached_json,
    write_cached_json,
)
from .models import ScanConfig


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
        elif config.ema_condition == "Close < EMA":
            matches &= latest["Close"] < latest["EMA"]
    if "RSI" in config.selected_indicators:
        if config.rsi_condition == "RSI >":
            matches &= latest["RSI"] > config.rsi_value
        elif config.rsi_condition == "RSI <":
            matches &= latest["RSI"] < config.rsi_value
    return bool(matches)


def get_last_ema_cross_info(enriched: pd.DataFrame) -> tuple[str, int | None, bool | None]:
    valid = enriched[["Close", "EMA"]].dropna().copy()
    if len(valid) < 2:
        return "", None, None

    relation = valid["Close"] >= valid["EMA"]
    crossed = relation.ne(relation.shift(1)).fillna(False)
    cross_positions = valid.index[crossed]
    if len(cross_positions) == 0:
        return "", None, None

    last_cross_index = cross_positions[-1]
    last_cross_position = valid.index.get_loc(last_cross_index)
    days_since_cross = len(valid) - last_cross_position
    current_relation = bool(relation.iloc[last_cross_position])

    cross_label = (
        last_cross_index.strftime("%Y-%m-%d")
        if hasattr(last_cross_index, "strftime")
        else str(last_cross_index)
    )
    return cross_label, int(days_since_cross), current_relation


def get_cross_status_label(days_since_cross: int | None, is_upward_cross: bool | None) -> str:
    if days_since_cross is None or is_upward_cross is None:
        return ""

    direction = "Upward" if is_upward_cross else "Downward"
    if days_since_cross == 1:
        return f"{direction} Cross On Latest Candle"
    if days_since_cross == 2:
        return f"{direction} Cross On Previous Candle"
    return direction


def apply_scan_window(frame: pd.DataFrame, config: ScanConfig) -> tuple[pd.DataFrame, pd.DataFrame]:
    if frame.empty:
        return frame, frame

    working = frame.copy()
    working.index = pd.to_datetime(working.index)

    start_ts = pd.Timestamp(config.start_date)
    end_ts = pd.Timestamp(config.end_date) + pd.Timedelta(days=1) - pd.Timedelta(microseconds=1)

    upto_end = working[working.index <= end_ts].copy()
    in_window = upto_end[upto_end.index >= start_ts].copy()
    return upto_end, in_window


def scan_symbol(symbol: str, config: ScanConfig) -> dict[str, Any] | None:
    required_candles = get_required_candles(config)
    frame = get_price_history(symbol, config)
    if frame.empty or len(frame) < required_candles:
        return None

    upto_end_frame, in_window_frame = apply_scan_window(frame, config)
    if in_window_frame.empty:
        return None

    enriched = apply_indicators(upto_end_frame, config)
    required_columns = ["Close"]
    if "EMA" in config.selected_indicators:
        required_columns.append("EMA")
    if "RSI" in config.selected_indicators:
        required_columns.append("RSI")
    valid_rows = enriched.dropna(subset=required_columns).copy()
    if valid_rows.empty:
        return None

    start_ts = pd.Timestamp(config.start_date)
    end_ts = pd.Timestamp(config.end_date) + pd.Timedelta(days=1) - pd.Timedelta(microseconds=1)
    window_valid_rows = valid_rows[(valid_rows.index >= start_ts) & (valid_rows.index <= end_ts)].copy()
    if window_valid_rows.empty:
        return None

    latest = window_valid_rows.iloc[-1]
    if not row_matches_filters(latest, config):
        return None

    valid_upto_latest = valid_rows[valid_rows.index <= latest.name].copy()
    last_cross_date, days_since_cross, is_upward_cross = get_last_ema_cross_info(valid_upto_latest)
    fresh_cross_value = get_cross_status_label(days_since_cross, is_upward_cross)

    latest_position = valid_upto_latest.index.get_loc(latest.name)
    previous_close = valid_upto_latest["Close"].iloc[latest_position - 1] if latest_position > 0 else latest["Close"]
    change_pct = ((latest["Close"] - previous_close) / previous_close) * 100 if previous_close else 0.0
    latest_candle_date = latest.name.strftime("%Y-%m-%d") if hasattr(latest.name, "strftime") else str(latest.name)
    return {
        "Symbol": symbol,
        "Close": round(float(latest["Close"]), 2),
        "Change %": round(float(change_pct), 2),
        "EMA": round(float(latest["EMA"]), 2),
        "RSI": round(float(latest["RSI"]), 2),
        "Latest Candle Date": latest_candle_date,
        "Last Cross Date": last_cross_date,
        "Days Since Cross": days_since_cross,
        "Fresh Cross": fresh_cross_value,
        "Updated": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


def scan_universes(config: ScanConfig, use_disk_cache: bool = True) -> tuple[pd.DataFrame, str]:
    cache_file = SCAN_CACHE_DIR / f"{config.scan_cache_key()}.json"
    if use_disk_cache:
        cached = read_cached_json(cache_file, max_age_hours=6)
        if cached:
            return pd.DataFrame(cached), "Loaded from saved cache"

    symbols = expand_universes(config.selected_universes, config.custom_symbols)
    if not symbols:
        return pd.DataFrame(), "No symbols found for the selected universe"

    refresh_summary = prefetch_price_history(symbols, config, force_refresh=False, show_progress=True)
    results: list[dict[str, Any]] = []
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
    return result_frame, f"Fresh scan completed | reused local cache: {refresh_summary['cached']} | refreshed: {refresh_summary['downloaded']}"


def cache_scan_results(config: ScanConfig, result_frame: pd.DataFrame) -> None:
    cache_file = SCAN_CACHE_DIR / f"{config.scan_cache_key()}.json"
    write_cached_json(cache_file, result_frame.to_dict(orient="records"))
