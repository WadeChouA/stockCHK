"""自選股批次掃描、終端機報表顯示與 CSV 匯出。"""

from __future__ import annotations

import csv
from pathlib import Path

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from stock_analyzer.data import fetch_history
from stock_analyzer.strategies import (
    ACTION_PRIORITY,
    STRATEGIES,
    SignalResult,
    StrategyKey,
    analyze_stock,
)

_ACTION_STYLE: dict[str, str] = {
    "強力買進": "bold green",
    "偏多買進": "green",
    "觀望": "dim white",
    "偏空賣出": "red",
    "強力賣出": "bold red",
}


def scan_watchlist(
    tickers: list[str],
    strategy: StrategyKey = "composite",
    period: str = "6mo",
    console: Console | None = None,
) -> tuple[list[SignalResult], list[tuple[str, str]]]:
    """批次掃描多檔股票，回傳（成功分析結果清單、失敗項目清單）。"""
    results: list[SignalResult] = []
    errors: list[tuple[str, str]] = []
    out = console or Console()

    with out.status(
        f"[bold cyan]正在掃描 {len(tickers)} 檔股票（策略：{STRATEGIES[strategy]}）...",
        spinner="dots",
    ):
        for raw in tickers:
            try:
                symbol, df = fetch_history(raw, period=period)
                results.append(analyze_stock(symbol, df, strategy=strategy))
            except Exception as exc:  # noqa: BLE001
                errors.append((raw, str(exc)))

    results.sort(key=lambda r: (ACTION_PRIORITY.get(r.action, 9), -abs(r.score)))
    return results, errors


def render_scan_report(
    results: list[SignalResult],
    errors: list[tuple[str, str]],
    strategy: StrategyKey,
    only_signals: bool = False,
    show_details: bool = True,
    console: Console | None = None,
) -> None:
    """以 Rich 彩色表格輸出自選股掃描結果。"""
    out = console or Console()
    display_rows = [r for r in results if r.is_actionable] if only_signals else results

    buy_count = sum(1 for r in results if "買進" in r.action)
    sell_count = sum(1 for r in results if "賣出" in r.action)
    hold_count = sum(1 for r in results if r.action == "觀望")

    out.print(
        Panel(
            f"[bold]策略[/bold]：{STRATEGIES[strategy]}\n"
            f"[bold]掃描統計[/bold]：共 {len(results)} 檔 ｜ "
            f"[green]買進訊號 {buy_count} 檔[/green] ｜ "
            f"[red]賣出訊號 {sell_count} 檔[/red] ｜ "
            f"觀望 {hold_count} 檔\n"
            "[dim]※ 技術指標僅供學習與參考，不構成任何投資建議。[/dim]",
            title="📈 股票買賣點位批次掃描報告",
            border_style="cyan",
        )
    )

    if not display_rows:
        out.print("[yellow]目前篩選條件下沒有符合的買賣訊號標的。[/yellow]")
    else:
        table = Table(show_header=True, header_style="bold cyan")
        table.add_column("代號", style="bold", no_wrap=True)
        table.add_column("收盤價", justify="right", no_wrap=True)
        table.add_column("漲跌", justify="right", no_wrap=True)
        table.add_column("訊號", justify="center", no_wrap=True)
        table.add_column("評分", justify="right", no_wrap=True)
        table.add_column("停損 / 停利", justify="right", no_wrap=True)

        for item in display_rows:
            chg_style = "green" if item.change_pct >= 0 else "red"
            chg_text = f"[{chg_style}]{item.change_pct:+.2f}%[/{chg_style}]"
            action_style = _ACTION_STYLE.get(item.action, "white")
            action_text = f"[{action_style}]{item.action}[/{action_style}]"

            table.add_row(
                item.ticker,
                f"{item.latest_price:,.2f}",
                chg_text,
                action_text,
                f"{item.score:+d}/{item.max_score}",
                f"{item.stop_loss:,.1f} / {item.take_profit:,.1f}",
            )

        out.print(table)

        if show_details:
            out.print("\n[bold cyan]🔍 各標的詳細點位與判斷依據：[/bold cyan]")
            for item in display_rows:
                action_style = _ACTION_STYLE.get(item.action, "white")
                rsi = item.indicators.get("RSI14")
                k9 = item.indicators.get("K9")
                d9 = item.indicators.get("D9")
                rsi_s = f"{rsi:.1f}" if rsi is not None else "-"
                kd_s = (
                    f"{k9:.0f},{d9:.0f}" if k9 is not None and d9 is not None else "-"
                )
                reasons_str = "；".join(item.reasons)
                out.print(
                    f"  • [bold]{item.ticker}[/bold] ({item.date}) "
                    f"[{action_style}][{item.action}][/{action_style}] "
                    f"支撐 {item.support:,.2f} / 壓力 {item.resistance:,.2f} "
                    f"｜ RSI {rsi_s} ｜ KD {kd_s}\n"
                    f"    └ {reasons_str}"
                )

    if errors:
        out.print("\n[bold yellow]⚠ 以下標的無法取得資料：[/bold yellow]")
        for raw, msg in errors:
            out.print(f"  • {raw}：{msg}")


def export_results_csv(results: list[SignalResult], output_path: Path) -> Path:
    """將掃描結果匯出為 UTF-8 BOM CSV（Excel 可直接正常開啟中文）。"""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "代號",
        "日期",
        "策略",
        "收盤價",
        "漲跌幅(%)",
        "訊號",
        "評分",
        "參考支撐",
        "參考壓力",
        "參考停損",
        "參考停利",
        "MA5",
        "MA20",
        "MA60",
        "RSI14",
        "K9",
        "D9",
        "判斷依據",
    ]
    with output_path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in results:
            writer.writerow(
                {
                    "代號": r.ticker,
                    "日期": r.date,
                    "策略": STRATEGIES[r.strategy],
                    "收盤價": r.latest_price,
                    "漲跌幅(%)": r.change_pct,
                    "訊號": r.action,
                    "評分": f"{r.score}/{r.max_score}",
                    "參考支撐": r.support,
                    "參考壓力": r.resistance,
                    "參考停損": r.stop_loss,
                    "參考停利": r.take_profit,
                    "MA5": r.indicators.get("MA5", ""),
                    "MA20": r.indicators.get("MA20", ""),
                    "MA60": r.indicators.get("MA60", ""),
                    "RSI14": r.indicators.get("RSI14", ""),
                    "K9": r.indicators.get("K9", ""),
                    "D9": r.indicators.get("D9", ""),
                    "判斷依據": "；".join(r.reasons),
                }
            )
    return output_path
