from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass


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
