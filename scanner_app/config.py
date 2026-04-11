from __future__ import annotations

from pathlib import Path


APP_DIR = Path(__file__).resolve().parent.parent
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
    "Nifty Total Market": {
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
    "Nifty Total Market": ["RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "INFY.NS", "SBIN.NS"],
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
