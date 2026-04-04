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
        matches &= latest["Close"] > latest["EMA"] if config.ema_condition == "Close > EMA" else latest["Close"] < latest["EMA"]
    if "RSI" in config.selected_indicators:
        matches &= latest["RSI"] > config.rsi_value if config.rsi_condition == "RSI >" else latest["RSI"] < config.rsi_value
    return bool(matches)


def get_last_ema_cross_info(enriched: pd.DataFrame) -> tuple[str, int | None]:
    valid = enriched[["Close", "EMA"]].dropna().copy()
    if len(valid) < 2:
        return "", None

    relation = valid["Close"] >= valid["EMA"]
    crossed = relation.ne(relation.shift(1)).fillna(False)
    cross_positions = valid.index[crossed]
    if len(cross_positions) == 0:
        return "", None

    last_cross_index = cross_positions[-1]
    last_cross_position = valid.index.get_loc(last_cross_index)
    days_since_cross = len(valid) - last_cross_position - 1

    cross_label = (
        last_cross_index.strftime("%Y-%m-%d")
        if hasattr(last_cross_index, "strftime")
        else str(last_cross_index)
    )
    return cross_label, int(days_since_cross)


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

    last_cross_date, days_since_cross = get_last_ema_cross_info(enriched)
    previous_close = enriched["Close"].iloc[-2] if len(enriched) > 1 else latest["Close"]
    change_pct = ((latest["Close"] - previous_close) / previous_close) * 100 if previous_close else 0.0
    return {
        "Symbol": symbol,
        "Close": round(float(latest["Close"]), 2),
        "Change %": round(float(change_pct), 2),
        "EMA": round(float(latest["EMA"]), 2),
        "RSI": round(float(latest["RSI"]), 2),
        "Last Cross Date": last_cross_date,
        "Days Since Cross": days_since_cross,
        "Fresh Cross": "Yes" if days_since_cross == 1 else "",
        "Updated": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


def scan_universes(config: ScanConfig, use_disk_cache: bool = True) -> tuple[pd.DataFrame, str]:
    cache_file = SCAN_CACHE_DIR / f"{config.cache_key()}.json"
    if use_disk_cache:
        cached = read_cached_json(cache_file, max_age_hours=6)
        if cached:
            return pd.DataFrame(cached), "Loaded from saved cache"

    symbols = expand_universes(config.selected_universes)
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
    cache_file = SCAN_CACHE_DIR / f"{config.cache_key()}.json"
    write_cached_json(cache_file, result_frame.to_dict(orient="records"))
