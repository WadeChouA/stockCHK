"""三種可切換的股票買賣點位判斷策略（綜合評分、均線交叉、KD+RSI）。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import pandas as pd

from stock_analyzer.indicators import add_indicators

StrategyKey = Literal["composite", "ma", "kd_rsi"]

STRATEGIES: dict[StrategyKey, str] = {
    "composite": "綜合技術指標評分（MA + RSI + MACD + KD）",
    "ma": "均線交叉策略（MA5 / MA20 / MA60）",
    "kd_rsi": "KD + RSI 擺盪指標（超買超賣轉折）",
}

ACTION_PRIORITY: dict[str, int] = {
    "強力買進": 0,
    "偏多買進": 1,
    "強力賣出": 2,
    "偏空賣出": 3,
    "觀望": 4,
}


@dataclass(frozen=True)
class SignalResult:
    """單一股票的買賣點位分析結果。"""

    ticker: str
    strategy: StrategyKey
    date: str
    latest_price: float
    change_pct: float
    action: str
    score: int
    max_score: int
    support: float
    resistance: float
    stop_loss: float
    take_profit: float
    reasons: list[str]
    indicators: dict[str, float | None]

    @property
    def is_actionable(self) -> bool:
        """是否出現明確買進或賣出訊號（非觀望）。"""
        return self.action != "觀望"


def _safe_float(value: object) -> float | None:
    if value is None or pd.isna(value):
        return None
    return round(float(value), 2)


def _compute_price_levels(
    curr: pd.Series,
) -> tuple[float, float, float, float]:
    """依據近 20 日高低點與 ATR 計算參考支撐、壓力、停損與停利價位。"""
    close = float(curr["Close"])
    atr = float(curr["ATR14"]) if pd.notna(curr["ATR14"]) and curr["ATR14"] > 0 else 0.0

    support_val = (
        float(curr["SUPPORT_20"])
        if pd.notna(curr["SUPPORT_20"])
        else round(close * 0.95, 2)
    )
    resistance_val = (
        float(curr["RESISTANCE_20"])
        if pd.notna(curr["RESISTANCE_20"])
        else round(close * 1.05, 2)
    )

    if atr > 0:
        stop_loss = max(0.01, close - 2.0 * atr)
        take_profit = max(resistance_val, close + 3.0 * atr)
    else:
        stop_loss = max(0.01, close * 0.95)
        take_profit = max(resistance_val, close * 1.08)

    return (
        round(support_val, 2),
        round(resistance_val, 2),
        round(stop_loss, 2),
        round(take_profit, 2),
    )


def _score_to_action(score: int, strong_threshold: int, mild_threshold: int) -> str:
    if score >= strong_threshold:
        return "強力買進"
    if score >= mild_threshold:
        return "偏多買進"
    if score <= -strong_threshold:
        return "強力賣出"
    if score <= -mild_threshold:
        return "偏空賣出"
    return "觀望"


def _eval_ma_strategy(curr: pd.Series, prev: pd.Series) -> tuple[int, int, list[str]]:
    score = 0
    reasons: list[str] = []
    close = float(curr["Close"])
    ma5, ma20, ma60 = curr["MA5"], curr["MA20"], curr["MA60"]
    p_ma5, p_ma20 = prev["MA5"], prev["MA20"]

    if pd.notna(ma5) and pd.notna(ma20) and pd.notna(p_ma5) and pd.notna(p_ma20):
        if p_ma5 <= p_ma20 and ma5 > ma20:
            score += 3
            reasons.append("MA5 向上突破 MA20（黃金交叉）")
        elif p_ma5 >= p_ma20 and ma5 < ma20:
            score -= 3
            reasons.append("MA5 向下跌破 MA20（死亡交叉）")
        elif ma5 > ma20:
            score += 1
            reasons.append("MA5 位於 MA20 之上（短線偏多）")
        else:
            score -= 1
            reasons.append("MA5 位於 MA20 之下（短線偏空）")

    if pd.notna(ma60) and pd.notna(ma5) and pd.notna(ma20):
        if close > ma5 > ma20 > ma60:
            score += 2
            reasons.append("均線呈多頭排列（股價 > MA5 > MA20 > MA60）")
        elif close < ma5 < ma20 < ma60:
            score -= 2
            reasons.append("均線呈空頭排列（股價 < MA5 < MA20 < MA60）")
        elif close > ma60:
            score += 1
            reasons.append("股價站穩季線 MA60 之上")
        else:
            score -= 1
            reasons.append("股價位於季線 MA60 之下")
    elif pd.notna(ma20):
        if close > ma20:
            score += 1
            reasons.append("股價位於月線 MA20 之上")
        else:
            score -= 1
            reasons.append("股價位於月線 MA20 之下")

    return score, 5, reasons


def _eval_kd_rsi_strategy(
    curr: pd.Series, prev: pd.Series
) -> tuple[int, int, list[str]]:
    score = 0
    reasons: list[str] = []
    k_val, d_val = float(curr["K9"]), float(curr["D9"])
    p_k, p_d = float(prev["K9"]), float(prev["D9"])
    rsi = curr["RSI14"]

    if p_k <= p_d and k_val > d_val:
        if k_val < 35:
            score += 3
            reasons.append(f"KD 低檔黃金交叉（K={k_val:.1f}, D={d_val:.1f}）")
        else:
            score += 2
            reasons.append(f"KD 黃金交叉（K={k_val:.1f}, D={d_val:.1f}）")
    elif p_k >= p_d and k_val < d_val:
        if k_val > 65:
            score -= 3
            reasons.append(f"KD 高檔死亡交叉（K={k_val:.1f}, D={d_val:.1f}）")
        else:
            score -= 2
            reasons.append(f"KD 死亡交叉（K={k_val:.1f}, D={d_val:.1f}）")
    elif k_val < 20:
        score += 2
        reasons.append(f"KD 進入超賣區（K={k_val:.1f} < 20）")
    elif k_val > 80:
        score -= 2
        reasons.append(f"KD 進入超買區（K={k_val:.1f} > 80）")
    elif k_val > d_val:
        score += 1
        reasons.append(f"K 值高於 D 值（K={k_val:.1f} > D={d_val:.1f}）")
    else:
        score -= 1
        reasons.append(f"K 值低於 D 值（K={k_val:.1f} < D={d_val:.1f}）")

    if pd.notna(rsi):
        rsi_f = float(rsi)
        if rsi_f <= 30:
            score += 2
            reasons.append(f"RSI14={rsi_f:.1f} 進入超賣區（≤30）")
        elif rsi_f >= 70:
            score -= 2
            reasons.append(f"RSI14={rsi_f:.1f} 進入超買區（≥70）")
        elif rsi_f <= 45:
            score += 1
            reasons.append(f"RSI14={rsi_f:.1f} 偏低具反彈空間")
        elif rsi_f >= 55:
            score -= 1
            reasons.append(f"RSI14={rsi_f:.1f} 偏高留意獲利了結")

    return score, 5, reasons


def _eval_composite_strategy(
    curr: pd.Series, prev: pd.Series
) -> tuple[int, int, list[str]]:
    score = 0
    reasons: list[str] = []
    close = float(curr["Close"])

    # 1. 均線趨勢（-2 ~ +2）
    ma5, ma20, ma60 = curr["MA5"], curr["MA20"], curr["MA60"]
    p_ma5, p_ma20 = prev["MA5"], prev["MA20"]
    if pd.notna(ma5) and pd.notna(ma20) and pd.notna(p_ma5) and pd.notna(p_ma20):
        if p_ma5 <= p_ma20 and ma5 > ma20:
            score += 2
            reasons.append("MA5 黃金交叉 MA20")
        elif p_ma5 >= p_ma20 and ma5 < ma20:
            score -= 2
            reasons.append("MA5 死亡交叉 MA20")
        elif close > ma20 and (pd.isna(ma60) or ma20 >= ma60):
            score += 1
            reasons.append("均線趨勢偏多（股價在 MA20 上方）")
        elif close < ma20 and (pd.isna(ma60) or ma20 <= ma60):
            score -= 1
            reasons.append("均線趨勢偏空（股價在 MA20 下方）")

    # 2. MACD 動能（-2 ~ +2）
    dif, sig = float(curr["MACD_DIF"]), float(curr["MACD_SIGNAL"])
    p_dif, p_sig = float(prev["MACD_DIF"]), float(prev["MACD_SIGNAL"])
    hist = float(curr["MACD_HIST"])
    if p_dif <= p_sig and dif > sig:
        score += 2
        reasons.append("MACD 黃金交叉（DIF 向上穿越訊號線）")
    elif p_dif >= p_sig and dif < sig:
        score -= 2
        reasons.append("MACD 死亡交叉（DIF 向下跌破訊號線）")
    elif hist > 0:
        score += 1
        reasons.append("MACD 柱狀體為正（多方動能）")
    else:
        score -= 1
        reasons.append("MACD 柱狀體為負（空方動能）")

    # 3. RSI14（-2 ~ +2）
    if pd.notna(curr["RSI14"]):
        rsi_f = float(curr["RSI14"])
        if rsi_f <= 30:
            score += 2
            reasons.append(f"RSI14={rsi_f:.1f} 超賣（≤30）")
        elif rsi_f >= 70:
            score -= 2
            reasons.append(f"RSI14={rsi_f:.1f} 超買（≥70）")
        elif rsi_f < 45:
            score += 1
            reasons.append(f"RSI14={rsi_f:.1f} 偏低")
        elif rsi_f > 60:
            score -= 1
            reasons.append(f"RSI14={rsi_f:.1f} 偏熱")

    # 4. KD9（-2 ~ +2）
    k_val, d_val = float(curr["K9"]), float(curr["D9"])
    p_k, p_d = float(prev["K9"]), float(prev["D9"])
    if p_k <= p_d and k_val > d_val:
        score += 2
        reasons.append(f"KD 黃金交叉（K={k_val:.1f}, D={d_val:.1f}）")
    elif p_k >= p_d and k_val < d_val:
        score -= 2
        reasons.append(f"KD 死亡交叉（K={k_val:.1f}, D={d_val:.1f}）")
    elif k_val < 20:
        score += 1
        reasons.append(f"KD 低檔超賣（K={k_val:.1f}）")
    elif k_val > 80:
        score -= 1
        reasons.append(f"KD 高檔超買（K={k_val:.1f}）")

    return score, 8, reasons


def analyze_stock(
    ticker: str,
    df: pd.DataFrame,
    strategy: StrategyKey = "composite",
) -> SignalResult:
    """依據指定策略分析單一股票的歷史日 K 資料並回傳買賣點位建議。"""
    if strategy not in STRATEGIES:
        raise ValueError(f"不支援的策略：{strategy}，可用策略：{list(STRATEGIES)}")
    if len(df) < 20:
        raise ValueError(f"{ticker} 資料筆數不足（{len(df)} 筆，至少需要 20 筆）")

    enriched = add_indicators(df)
    curr = enriched.iloc[-1]
    prev = enriched.iloc[-2]

    if strategy == "ma":
        score, max_score, reasons = _eval_ma_strategy(curr, prev)
        action = _score_to_action(score, strong_threshold=4, mild_threshold=2)
    elif strategy == "kd_rsi":
        score, max_score, reasons = _eval_kd_rsi_strategy(curr, prev)
        action = _score_to_action(score, strong_threshold=4, mild_threshold=2)
    else:
        score, max_score, reasons = _eval_composite_strategy(curr, prev)
        action = _score_to_action(score, strong_threshold=5, mild_threshold=2)

    if not reasons:
        reasons.append("各項技術指標處於中性整理區間")

    latest_price = round(float(curr["Close"]), 2)
    prev_close = float(prev["Close"])
    change_pct = (
        round(((latest_price - prev_close) / prev_close) * 100.0, 2)
        if prev_close != 0
        else 0.0
    )

    support, resistance, stop_loss, take_profit = _compute_price_levels(curr)
    last_idx = enriched.index[-1]
    date_str = (
        last_idx.strftime("%Y-%m-%d")
        if hasattr(last_idx, "strftime")
        else str(last_idx)[:10]
    )

    return SignalResult(
        ticker=ticker,
        strategy=strategy,
        date=date_str,
        latest_price=latest_price,
        change_pct=change_pct,
        action=action,
        score=score,
        max_score=max_score,
        support=support,
        resistance=resistance,
        stop_loss=stop_loss,
        take_profit=take_profit,
        reasons=reasons,
        indicators={
            "MA5": _safe_float(curr["MA5"]),
            "MA20": _safe_float(curr["MA20"]),
            "MA60": _safe_float(curr["MA60"]),
            "RSI14": _safe_float(curr["RSI14"]),
            "MACD_DIF": _safe_float(curr["MACD_DIF"]),
            "MACD_SIGNAL": _safe_float(curr["MACD_SIGNAL"]),
            "K9": _safe_float(curr["K9"]),
            "D9": _safe_float(curr["D9"]),
        },
    )


def compute_signal_markers(
    enriched: pd.DataFrame,
    strategy: StrategyKey = "composite",
) -> pd.DataFrame:
    """回溯歷史日 K，標記指定策略的買進／賣出轉折點（供 K 線圖疊加箭頭使用）。"""
    if strategy not in STRATEGIES:
        raise ValueError(f"不支援的策略：{strategy}")

    records: list[dict[str, object]] = []
    prev_side = "HOLD"

    for i in range(20, len(enriched)):
        curr = enriched.iloc[i]
        prev = enriched.iloc[i - 1]
        if strategy == "ma":
            score, _, reasons = _eval_ma_strategy(curr, prev)
            action = _score_to_action(score, strong_threshold=4, mild_threshold=2)
        elif strategy == "kd_rsi":
            score, _, reasons = _eval_kd_rsi_strategy(curr, prev)
            action = _score_to_action(score, strong_threshold=4, mild_threshold=2)
        else:
            score, _, reasons = _eval_composite_strategy(curr, prev)
            action = _score_to_action(score, strong_threshold=5, mild_threshold=2)

        if "買進" in action:
            side = "BUY"
        elif "賣出" in action:
            side = "SELL"
        else:
            side = "HOLD"

        # 僅在訊號由非買轉買、或由非賣轉賣時標記，避免圖上箭頭過度擁擠
        if side in {"BUY", "SELL"} and side != prev_side:
            records.append(
                {
                    "date": enriched.index[i],
                    "side": side,
                    "action": action,
                    "price": float(curr["Low"]) * 0.985
                    if side == "BUY"
                    else float(curr["High"]) * 1.015,
                    "close": float(curr["Close"]),
                    "reason": "；".join(reasons[:2]),
                }
            )
        prev_side = side

    if not records:
        return pd.DataFrame(
            columns=["date", "side", "action", "price", "close", "reason"]
        )
    return pd.DataFrame(records)
