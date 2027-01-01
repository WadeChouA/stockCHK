"""策略歷史回測引擎（無未來函數：當日收盤訊號於隔日開盤價執行進出）。"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from stock_analyzer.indicators import add_indicators
from stock_analyzer.strategies import STRATEGIES, StrategyKey, evaluate_bar


@dataclass(frozen=True)
class TradeRecord:
    """單筆回測交易紀錄。"""

    entry_date: str
    entry_price: float
    exit_date: str
    exit_price: float
    return_pct: float
    holding_days: int
    exit_reason: str


@dataclass(frozen=True)
class BacktestSummary:
    """單一策略的完整歷史回測績效摘要。"""

    ticker: str
    strategy: StrategyKey
    start_date: str
    end_date: str
    total_return_pct: float
    buy_hold_return_pct: float
    excess_return_pct: float
    max_drawdown_pct: float
    win_rate_pct: float
    trade_count: int
    avg_return_pct: float
    currently_holding: bool
    trades: list[TradeRecord]
    equity_curve: pd.DataFrame


def _fmt_date(idx: object) -> str:
    return idx.strftime("%Y-%m-%d") if hasattr(idx, "strftime") else str(idx)[:10]


def run_backtest(
    ticker: str,
    df: pd.DataFrame,
    strategy: StrategyKey = "composite",
    fee_rate: float = 0.0015,
    stop_loss_pct: float = 0.0,
) -> BacktestSummary:
    """對歷史日 K 執行策略回測。

    交易規則（嚴格避免未來函數）：
    - 第 i 日收盤計算技術指標與買賣訊號。
    - 若空手且出現買進訊號，於第 i+1 日開盤價買進（扣除單邊手續費 fee_rate）。
    - 若持股且出現賣出訊號，於第 i+1 日開盤價賣出（扣除單邊手續費 fee_rate）。
    - 若設定 stop_loss_pct > 0，且持股期間收盤價跌破進場價 * (1 - stop_loss_pct)，
      於隔日開盤價執行停損出場。
    """
    if strategy not in STRATEGIES:
        raise ValueError(f"不支援的策略：{strategy}")
    if len(df) < 25:
        raise ValueError(f"{ticker} 資料不足，至少需要 25 個交易日才能進行回測")

    enriched = add_indicators(df)
    start_idx = 20
    cash = 100.0
    shares = 0.0
    entry_price = 0.0
    entry_date = ""
    entry_bar = 0
    pending_action: str | None = None
    pending_reason = ""
    trades: list[TradeRecord] = []

    base_close = float(enriched.iloc[start_idx]["Close"])
    curve_rows: list[dict[str, object]] = []

    for i in range(start_idx, len(enriched)):
        row = enriched.iloc[i]
        date_str = _fmt_date(enriched.index[i])
        open_p = float(row["Open"])
        close_p = float(row["Close"])

        # 1. 在今日開盤執行前一日收盤產生的掛單
        if pending_action == "BUY" and shares == 0.0 and open_p > 0:
            net_cash = cash * (1.0 - fee_rate)
            shares = net_cash / open_p
            cash = 0.0
            entry_price = open_p
            entry_date = date_str
            entry_bar = i
        elif pending_action == "SELL" and shares > 0.0 and open_p > 0:
            gross = shares * open_p
            cash = gross * (1.0 - fee_rate)
            ret_pct = (
                (open_p * (1.0 - fee_rate)) / (entry_price * (1.0 + fee_rate)) - 1.0
            ) * 100.0
            trades.append(
                TradeRecord(
                    entry_date=entry_date,
                    entry_price=round(entry_price, 2),
                    exit_date=date_str,
                    exit_price=round(open_p, 2),
                    return_pct=round(ret_pct, 2),
                    holding_days=max(1, i - entry_bar),
                    exit_reason=pending_reason or "策略賣出",
                )
            )
            shares = 0.0
            entry_price = 0.0
            entry_date = ""
        pending_action = None
        pending_reason = ""

        # 2. 紀錄當日收盤淨值（策略 vs 買進持有）
        strategy_eq = cash + shares * close_p
        bh_eq = (close_p / base_close) * 100.0 if base_close > 0 else 100.0
        curve_rows.append(
            {
                "date": enriched.index[i],
                "strategy_equity": round(strategy_eq, 2),
                "buy_hold_equity": round(bh_eq, 2),
            }
        )

        # 3. 評估當日收盤訊號，供隔日開盤執行（最後一日不掛單）
        if i < len(enriched) - 1:
            prev = enriched.iloc[i - 1]
            action, _, _, _ = evaluate_bar(row, prev, strategy)
            if shares == 0.0 and "買進" in action:
                pending_action = "BUY"
            elif shares > 0.0:
                if (
                    stop_loss_pct > 0
                    and entry_price > 0
                    and close_p <= entry_price * (1.0 - stop_loss_pct)
                ):
                    pending_action = "SELL"
                    pending_reason = f"觸發停損（-{stop_loss_pct * 100:.0f}%）"
                elif "賣出" in action:
                    pending_action = "SELL"
                    pending_reason = f"策略訊號（{action}）"

    # 若期末仍持有部位，列入未實現結算紀錄（供交易明細完整參考）
    currently_holding = shares > 0.0
    if currently_holding:
        last_close = float(enriched.iloc[-1]["Close"])
        last_date = _fmt_date(enriched.index[-1])
        ret_pct = ((last_close / (entry_price * (1.0 + fee_rate))) - 1.0) * 100.0
        trades.append(
            TradeRecord(
                entry_date=entry_date,
                entry_price=round(entry_price, 2),
                exit_date=f"{last_date}（持有中）",
                exit_price=round(last_close, 2),
                return_pct=round(ret_pct, 2),
                holding_days=max(1, len(enriched) - 1 - entry_bar),
                exit_reason="期末持有（未實現）",
            )
        )

    curve_df = pd.DataFrame(curve_rows)
    final_strat_eq = float(curve_df["strategy_equity"].iloc[-1])
    final_bh_eq = float(curve_df["buy_hold_equity"].iloc[-1])
    total_ret = round(final_strat_eq - 100.0, 2)
    bh_ret = round(final_bh_eq - 100.0, 2)
    excess_ret = round(total_ret - bh_ret, 2)

    # 最大回撤（MDD）
    running_peak = curve_df["strategy_equity"].cummax()
    drawdowns = (curve_df["strategy_equity"] - running_peak) / running_peak * 100.0
    max_dd = round(float(drawdowns.min()), 2)

    trade_count = len(trades)
    wins = sum(1 for t in trades if t.return_pct > 0)
    win_rate = round((wins / trade_count) * 100.0, 1) if trade_count > 0 else 0.0
    avg_ret = (
        round(sum(t.return_pct for t in trades) / trade_count, 2)
        if trade_count > 0
        else 0.0
    )

    return BacktestSummary(
        ticker=ticker,
        strategy=strategy,
        start_date=_fmt_date(enriched.index[start_idx]),
        end_date=_fmt_date(enriched.index[-1]),
        total_return_pct=total_ret,
        buy_hold_return_pct=bh_ret,
        excess_return_pct=excess_ret,
        max_drawdown_pct=max_dd,
        win_rate_pct=win_rate,
        trade_count=trade_count,
        avg_return_pct=avg_ret,
        currently_holding=currently_holding,
        trades=trades,
        equity_curve=curve_df,
    )


def compare_strategies(
    ticker: str,
    df: pd.DataFrame,
    fee_rate: float = 0.0015,
    stop_loss_pct: float = 0.0,
) -> list[BacktestSummary]:
    """對單一股票一次回測全部 5 種策略，依總報酬率由高到低排序。"""
    summaries = [
        run_backtest(
            ticker=ticker,
            df=df,
            strategy=strat_key,
            fee_rate=fee_rate,
            stop_loss_pct=stop_loss_pct,
        )
        for strat_key in STRATEGIES
    ]
    summaries.sort(key=lambda s: s.total_return_pct, reverse=True)
    return summaries
