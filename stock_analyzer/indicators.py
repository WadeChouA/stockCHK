"""常用技術指標計算（MA、RSI、MACD、台股標準 KD、ATR 與支撐壓力）。"""

from __future__ import annotations

import numpy as np
import pandas as pd


def _compute_kd(
    high: pd.Series,
    low: pd.Series,
    close: pd.Series,
    period: int = 9,
) -> tuple[pd.Series, pd.Series]:
    """計算台股慣用 9 日 KD（RSV 平滑係數 K = 2/3 前K + 1/3 RSV，初值 50）。"""
    low_n = low.rolling(window=period, min_periods=period).min()
    high_n = high.rolling(window=period, min_periods=period).max()
    denom = (high_n - low_n).replace(0, np.nan)
    rsv = ((close - low_n) / denom * 100.0).fillna(50.0)

    k_values = np.empty(len(close), dtype=float)
    d_values = np.empty(len(close), dtype=float)
    prev_k = 50.0
    prev_d = 50.0
    for idx, val in enumerate(rsv.to_numpy(dtype=float)):
        curr_k = (2.0 / 3.0) * prev_k + (1.0 / 3.0) * val
        curr_d = (2.0 / 3.0) * prev_d + (1.0 / 3.0) * curr_k
        k_values[idx] = curr_k
        d_values[idx] = curr_d
        prev_k = curr_k
        prev_d = curr_d

    return (
        pd.Series(k_values, index=close.index, name="K9"),
        pd.Series(d_values, index=close.index, name="D9"),
    )


def add_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """在 OHLCV DataFrame 上加入技術指標欄位並回傳新複本。"""
    out = df.copy()
    close = out["Close"].astype(float)
    high = out["High"].astype(float)
    low = out["Low"].astype(float)

    # 移動平均線
    out["MA5"] = close.rolling(window=5).mean()
    out["MA20"] = close.rolling(window=20).mean()
    out["MA60"] = close.rolling(window=60).mean()

    # RSI-14（Wilder 平滑法）
    delta = close.diff()
    gain = delta.clip(lower=0.0)
    loss = -delta.clip(upper=0.0)
    avg_gain = gain.ewm(alpha=1.0 / 14.0, min_periods=14, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1.0 / 14.0, min_periods=14, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    out["RSI14"] = (100.0 - (100.0 / (1.0 + rs))).where(avg_loss != 0, 100.0)
    out.loc[(avg_gain == 0) & (avg_loss == 0), "RSI14"] = 50.0

    # MACD (12, 26, 9)
    ema12 = close.ewm(span=12, adjust=False).mean()
    ema26 = close.ewm(span=26, adjust=False).mean()
    out["MACD_DIF"] = ema12 - ema26
    out["MACD_SIGNAL"] = out["MACD_DIF"].ewm(span=9, adjust=False).mean()
    out["MACD_HIST"] = out["MACD_DIF"] - out["MACD_SIGNAL"]

    # 台股標準 9 日 KD
    out["K9"], out["D9"] = _compute_kd(high, low, close, period=9)

    # ATR-14 與近 20 日支撐／壓力位
    prev_close = close.shift(1)
    tr = pd.concat(
        [
            high - low,
            (high - prev_close).abs(),
            (low - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    out["ATR14"] = tr.ewm(alpha=1.0 / 14.0, min_periods=14, adjust=False).mean()
    out["SUPPORT_20"] = low.rolling(window=20).min()
    out["RESISTANCE_20"] = high.rolling(window=20).max()

    # 布林通道（20 日均線 ± 2 倍標準差）與帶寬壓縮指標
    bb_std = close.rolling(window=20).std()
    out["BB_UPPER"] = out["MA20"] + 2.0 * bb_std
    out["BB_LOWER"] = out["MA20"] - 2.0 * bb_std
    out["BB_WIDTH"] = (out["BB_UPPER"] - out["BB_LOWER"]) / out["MA20"].replace(
        0, np.nan
    )
    out["BB_WIDTH_MIN20"] = out["BB_WIDTH"].rolling(window=20).min()

    # 量能與均線斜率（供突破確認與回檔買進使用）
    volume = out["Volume"].astype(float)
    out["VOL_MA20"] = volume.rolling(window=20).mean()
    out["VOL_RATIO"] = volume / out["VOL_MA20"].replace(0, np.nan)
    out["MA20_SLOPE"] = out["MA20"].diff(5)

    return out
