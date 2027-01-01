"""股票歷史資料下載與自選股清單讀取。"""

from __future__ import annotations

import re
from pathlib import Path

import pandas as pd
import yfinance as yf

_TW_NUMERIC_PATTERN = re.compile(r"^\d{4,6}[A-Z]?$")


def normalize_ticker(raw: str) -> str:
    """標準化股票代號；若為台股純數字代號（如 2330、0050、00631L），自動補上 .TW。"""
    symbol = raw.strip().upper()
    if not symbol:
        raise ValueError("股票代號不可為空白")
    if "." not in symbol and _TW_NUMERIC_PATTERN.match(symbol):
        return f"{symbol}.TW"
    return symbol


def load_watchlist(path: Path) -> list[str]:
    """讀取自選股清單檔案，自動忽略空白行與 # 註解並去除重複。"""
    if not path.exists():
        raise FileNotFoundError(f"找不到自選股清單檔案：{path}")

    tickers: list[str] = []
    seen: set[str] = set()
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.split("#", maxsplit=1)[0].strip()
        if not line:
            continue
        key = line.upper()
        if key not in seen:
            seen.add(key)
            tickers.append(line)
    return tickers


def fetch_history(
    raw_ticker: str,
    period: str = "6mo",
    min_rows: int = 30,
) -> tuple[str, pd.DataFrame]:
    """取得股票日 K 歷史資料（OHLCV）。

    若輸入無後綴之台股數字代號且 .TW 查無資料，會自動嘗試上櫃後綴 .TWO。
    """
    cleaned = raw_ticker.strip().upper()
    normalized = normalize_ticker(cleaned)
    candidates = [normalized]
    if "." not in cleaned and normalized.endswith(".TW"):
        candidates.append(f"{cleaned}.TWO")

    for symbol in candidates:
        df = yf.Ticker(symbol).history(period=period, interval="1d", auto_adjust=True)
        if df is None or df.empty:
            continue
        required = {"Open", "High", "Low", "Close", "Volume"}
        if not required.issubset(df.columns):
            continue
        df = df[["Open", "High", "Low", "Close", "Volume"]].dropna()
        if len(df) >= min_rows:
            return symbol, df

    raise ValueError(
        f"無法取得足夠的歷史資料：{raw_ticker}（至少需要 {min_rows} 筆日 K 資料）"
    )
