from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass


@dataclass
class ScanConfig:
    selected_universes: list[str]
    custom_symbols: list[str]
    timeframe: str
    date_mode: str
    start_date: str
    end_date: str
    selected_indicators: list[str]
    ema_length: int
    ema_condition: str
    cross_filter: str
    cross_direction: str
    rsi_length: int
    rsi_condition: str
    rsi_value: float
    history_period: str

    def cache_key(self) -> str:
        payload = json.dumps(self.__dict__, sort_keys=True)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def scan_cache_key(self) -> str:
        payload = json.dumps(
            {
                "selected_universes": self.selected_universes,
                "custom_symbols": self.custom_symbols,
                "timeframe": self.timeframe,
                "date_mode": self.date_mode,
                "start_date": self.start_date,
                "end_date": self.end_date,
                "selected_indicators": self.selected_indicators,
                "ema_length": self.ema_length,
                "ema_condition": self.ema_condition,
                "rsi_length": self.rsi_length,
                "rsi_condition": self.rsi_condition,
                "rsi_value": self.rsi_value,
                "cross_filter": self.cross_filter,
                "cross_direction": self.cross_direction,
                "history_period": self.history_period,
            },
            sort_keys=True,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()
