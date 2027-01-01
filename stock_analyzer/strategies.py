"""五種可切換的股票買賣點位判斷策略（綜合評分、均線交叉、KD+RSI、布林突破、多頭回檔）。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import pandas as pd

from stock_analyzer.indicators import add_indicators

StrategyKey = Literal["composite", "ma", "kd_rsi", "bb_breakout", "pullback"]

STRATEGIES: dict[StrategyKey, str] = {
    "composite": "綜合技術指標評分（MA + RSI + MACD + KD）",
    "ma": "均線交叉策略（MA5 / MA20 / MA60）",
    "kd_rsi": "KD + RSI 擺盪指標（超買超賣轉折）",
    "bb_breakout": "布林通道壓縮突破（抓盤整帶量起漲）",
    "pullback": "多頭回檔買進（順勢回測月線不追高）",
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


def _eval_bb_breakout_strategy(
    curr: pd.Series, prev: pd.Series
) -> tuple[int, int, list[str]]:
    """布林通道壓縮突破策略：抓盤整收斂後的帶量向上突破或向下破底。"""
    score = 0
    reasons: list[str] = []
    close = float(curr["Close"])
    p_close = float(prev["Close"])
    bb_up, bb_lo, ma20 = curr["BB_UPPER"], curr["BB_LOWER"], curr["MA20"]
    p_up, p_lo = prev["BB_UPPER"], prev["BB_LOWER"]
    bb_w = curr.get("BB_WIDTH")
    bb_w_min = curr.get("BB_WIDTH_MIN20")
    vol_ratio = curr.get("VOL_RATIO")

    if pd.isna(bb_up) or pd.isna(bb_lo) or pd.isna(ma20):
        return 0, 6, ["布林通道資料尚未齊全（需至少 20 日）"]

    # 1. 是否處於或剛離開壓縮收斂期（Squeeze）
    is_squeezed = False
    if pd.notna(bb_w) and pd.notna(bb_w_min) and float(bb_w_min) > 0:
        if float(bb_w) <= float(bb_w_min) * 1.2 or float(bb_w) < 0.10:
            is_squeezed = True

    # 2. 突破上軌 / 跌破下軌判斷
    if pd.notna(p_up) and p_close <= float(p_up) and close > float(bb_up):
        score += 3
        reasons.append("股價向上突破布林上軌（波段突破訊號）")
        if is_squeezed:
            score += 1
            reasons.append("布林帶寬收斂後轉折向上（壓縮突破）")
        if pd.notna(vol_ratio):
            vr = float(vol_ratio)
            if vr >= 1.5:
                score += 2
                reasons.append(f"伴隨明顯放量確認（量比 {vr:.1f}x）")
            elif vr < 0.8:
                score -= 1
                reasons.append(f"突破量能偏縮（量比 {vr:.1f}x，留意假突破）")
    elif close > float(bb_up):
        score += 2
        reasons.append("股價沿布林上軌強勢推進")
        if pd.notna(vol_ratio) and float(vol_ratio) >= 1.3:
            score += 1
            reasons.append(f"量能維持熱度（量比 {float(vol_ratio):.1f}x）")
    elif pd.notna(p_lo) and p_close >= float(p_lo) and close < float(bb_lo):
        score -= 3
        reasons.append("股價向下跌破布林下軌（破底轉弱）")
        if pd.notna(vol_ratio) and float(vol_ratio) >= 1.5:
            score -= 2
            reasons.append(f"伴隨放量下殺（量比 {float(vol_ratio):.1f}x）")
    elif close < float(bb_lo):
        score -= 2
        reasons.append("股價持續壓在布林下軌之下（弱勢下行）")
    else:
        # 在通道內：檢視中軌（MA20）位置與壓縮蓄勢
        if close >= float(ma20):
            score += 1
            reasons.append("股價位於布林中軌（MA20）之上")
            if is_squeezed:
                score += 1
                reasons.append("布林通道明顯收斂壓縮，留意向上變盤機會")
        else:
            score -= 1
            reasons.append("股價位於布林中軌（MA20）之下")
            if pd.notna(p_close) and p_close >= float(ma20):
                score -= 1
                reasons.append("跌破布林中軌支撐，短線轉弱")

    return score, 6, reasons


def _eval_pullback_strategy(
    curr: pd.Series, prev: pd.Series
) -> tuple[int, int, list[str]]:
    """多頭回檔買進策略：長線多頭趨勢中，趁短線拉回月線支撐縮量止跌時進場。"""
    score = 0
    reasons: list[str] = []
    close = float(curr["Close"])
    open_p = float(curr["Open"])
    low_p = float(curr["Low"])
    p_close = float(prev["Close"])
    ma20 = curr["MA20"]
    ma60 = curr["MA60"]
    ma20_slope = curr.get("MA20_SLOPE")
    rsi = curr["RSI14"]
    vol_ratio = curr.get("VOL_RATIO")

    if pd.isna(ma20):
        return 0, 6, ["均線資料尚未齊全（需至少 20 日）"]

    ma20_f = float(ma20)
    dist_ma20 = (close - ma20_f) / ma20_f if ma20_f > 0 else 0.0

    # 1. 長線大趨勢過濾（季線 MA60 與月線斜率）
    in_uptrend = False
    if pd.notna(ma60):
        ma60_f = float(ma60)
        slope_up = pd.notna(ma20_slope) and float(ma20_slope) > 0
        if close > ma60_f and ma20_f >= ma60_f and slope_up:
            in_uptrend = True
            score += 2
            reasons.append("長線多頭格局（股價與 MA20 站穩季線之上且月線上揚）")
        elif close > ma60_f:
            in_uptrend = True
            score += 1
            reasons.append("股價維持在季線 MA60 之上")
        elif close < ma60_f and ma20_f < ma60_f:
            score -= 3
            reasons.append("長線處於空頭格局（股價與月線均在季線之下，不建議逆勢接刀）")
        else:
            score -= 1
            reasons.append("股價跌落季線 MA60 下方，趨勢轉弱")
    else:
        if pd.notna(ma20_slope) and float(ma20_slope) > 0 and close >= ma20_f * 0.98:
            in_uptrend = True
            score += 1
            reasons.append("月線 MA20 維持上揚趨勢")

    # 2. 回測月線支撐買點 vs 乖離過大追高警示
    if in_uptrend:
        if -0.025 <= dist_ma20 <= 0.04:
            if close >= open_p or close > p_close or low_p <= ma20_f * 1.015:
                score += 2
                reasons.append(
                    f"回測月線 MA20 支撐並止跌企穩（距月線 {dist_ma20:+.1%}）"
                )
            else:
                score += 1
                reasons.append(
                    f"拉回接近月線支撐區（距月線 {dist_ma20:+.1%}，觀察止跌）"
                )
            if pd.notna(vol_ratio) and float(vol_ratio) <= 0.95:
                score += 1
                reasons.append(f"回檔量縮籌碼安定（量比 {float(vol_ratio):.1f}x）")
        elif dist_ma20 > 0.12:
            score -= 2
            reasons.append(
                f"短線正乖離過大（距月線 {dist_ma20:+.1%}），不宜追高可留意分批停利"
            )
        elif dist_ma20 < -0.03:
            score -= 2
            reasons.append(f"跌破月線 MA20 支撐（{dist_ma20:+.1%}），留意短線轉弱")

        if pd.notna(rsi):
            rsi_f = float(rsi)
            if 35 <= rsi_f <= 52:
                score += 1
                reasons.append(f"多頭回檔期間 RSI14={rsi_f:.1f} 降溫至健康區間")
            elif rsi_f >= 75:
                score -= 2
                reasons.append(f"RSI14={rsi_f:.1f} 短線過熱，等待拉回再布局")
    else:
        if dist_ma20 < -0.02:
            score -= 1
            reasons.append(f"股價弱於月線（{dist_ma20:+.1%}），建議保守觀望或減碼")

    return score, 6, reasons


def evaluate_bar(
    curr: pd.Series,
    prev: pd.Series,
    strategy: StrategyKey,
) -> tuple[str, int, int, list[str]]:
    """對單一 K 線執行指定策略評分，回傳 (action, score, max_score, reasons)。"""
    if strategy == "ma":
        score, max_score, reasons = _eval_ma_strategy(curr, prev)
        action = _score_to_action(score, strong_threshold=4, mild_threshold=2)
    elif strategy == "kd_rsi":
        score, max_score, reasons = _eval_kd_rsi_strategy(curr, prev)
        action = _score_to_action(score, strong_threshold=4, mild_threshold=2)
    elif strategy == "bb_breakout":
        score, max_score, reasons = _eval_bb_breakout_strategy(curr, prev)
        action = _score_to_action(score, strong_threshold=4, mild_threshold=2)
    elif strategy == "pullback":
        score, max_score, reasons = _eval_pullback_strategy(curr, prev)
        action = _score_to_action(score, strong_threshold=4, mild_threshold=2)
    else:
        score, max_score, reasons = _eval_composite_strategy(curr, prev)
        action = _score_to_action(score, strong_threshold=5, mild_threshold=2)

    if not reasons:
        reasons.append("各項技術指標處於中性整理區間")
    return action, score, max_score, reasons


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
    action, score, max_score, reasons = evaluate_bar(curr, prev, strategy)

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
            "VOL_RATIO": _safe_float(curr.get("VOL_RATIO")),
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
        action, _, _, reasons = evaluate_bar(curr, prev, strategy)

        if "買進" in action:
            side = "BUY"
        elif "賣出" in action:
            side = "SELL"
        else:
            side = "HOLD"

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
