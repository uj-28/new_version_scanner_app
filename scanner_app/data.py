from __future__ import annotations

import json
import time
from datetime import datetime
from io import StringIO
from pathlib import Path
from typing import Any

import pandas as pd
import requests
import streamlit as st
import yfinance as yf

from .config import (
    BATCH_SIZE,
    DEFAULT_SYMBOL_FALLBACKS,
    PERIOD_TRADING_DAYS,
    PRICE_CACHE_DIR,
    PRICE_CACHE_TTL_MINUTES,
    STATUS_CACHE_FILE,
    UNIVERSE_CACHE_DIR,
    UNIVERSE_SOURCES,
)
from .models import ScanConfig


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
                    response = requests.get(url, timeout=30, headers={"User-Agent": "Mozilla/5.0"})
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
    return {"downloaded": downloaded_count, "cached": cached_count, "missing_or_stale": len(stale_or_missing)}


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


def expand_universes(selected_universes: list[str]) -> list[str]:
    symbols: set[str] = set()
    for universe_name in selected_universes:
        symbols.update(get_universe_symbols(universe_name))
    return sorted(symbols)
