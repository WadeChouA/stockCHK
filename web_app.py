"""Streamlit + Plotly 股票買賣點位互動式網頁儀表板。"""

from __future__ import annotations

import io
import os
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

from stock_analyzer.backtest import BacktestSummary, compare_strategies, run_backtest
from stock_analyzer.data import fetch_history, load_watchlist
from stock_analyzer.indicators import add_indicators
from stock_analyzer.strategies import (
    ACTION_PRIORITY,
    STRATEGIES,
    SignalResult,
    StrategyKey,
    analyze_stock,
    compute_signal_markers,
)

PROJECT_ROOT = Path(__file__).resolve().parent
DEFAULT_WATCHLIST = PROJECT_ROOT / "watchlist.txt"
DEFAULT_FALLBACK_TEXT = "2330.TW\n0050.TW\n2317.TW\n2454.TW\nNVDA\nAAPL\nMSFT\nTSLA\n"

st.set_page_config(
    page_title="股票買賣點掃描器",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded",
)


def _is_cloud_env() -> bool:
    """偵測是否在 Streamlit Community Cloud 或容器雲端環境中運行。"""
    return bool(
        os.environ.get("STREAMLIT_SHARING_MODE")
        or os.environ.get("IS_STREAMLIT_CLOUD")
        or str(PROJECT_ROOT).startswith("/mount/src/")
    )


def _parse_tickers(raw: str) -> list[str]:
    """解析多行或以逗號／空白分隔的股票代號，自動忽略 # 註解並去重。"""
    tokens: list[str] = []
    for raw_line in raw.splitlines():
        clean_line = raw_line.split("#", maxsplit=1)[0].strip()
        if not clean_line:
            continue
        tokens.extend(
            t.strip() for t in re.split(r"[\s,，、;；]+", clean_line) if t.strip()
        )

    seen: set[str] = set()
    out: list[str] = []
    for token in tokens:
        k = token.upper()
        if k not in seen:
            seen.add(k)
            out.append(token)
    return out


def _get_default_watchlist_text() -> str:
    if DEFAULT_WATCHLIST.exists():
        return DEFAULT_WATCHLIST.read_text(encoding="utf-8")
    return DEFAULT_FALLBACK_TEXT


def _init_session_watchlist() -> None:
    if "watchlist_text" in st.session_state:
        return

    # 若網址列帶有 ?tickers=2330,0050,NVDA，自動載入該個人書籤清單
    qp_tickers = st.query_params.get("tickers", "")
    if isinstance(qp_tickers, list):
        qp_tickers = ",".join(qp_tickers)
    if qp_tickers.strip():
        parsed = _parse_tickers(qp_tickers)
        if parsed:
            st.session_state["watchlist_text"] = "\n".join(parsed) + "\n"
            return

    st.session_state["watchlist_text"] = _get_default_watchlist_text()


@st.cache_data(ttl=300, show_spinner=False)
def _cached_fetch(raw_ticker: str, period: str) -> tuple[str, pd.DataFrame]:
    return fetch_history(raw_ticker, period=period)


def _run_batch_scan(
    tickers: list[str],
    strategy: StrategyKey,
    period: str,
) -> tuple[
    list[SignalResult],
    dict[str, pd.DataFrame],
    dict[str, pd.DataFrame],
    list[tuple[str, str]],
]:
    results: list[SignalResult] = []
    histories: dict[str, pd.DataFrame] = {}
    raw_histories: dict[str, pd.DataFrame] = {}
    errors: list[tuple[str, str]] = []

    def _worker(raw_t: str) -> tuple[SignalResult, pd.DataFrame, pd.DataFrame]:
        symbol, df = _cached_fetch(raw_t, period)
        enriched = add_indicators(df)
        sig = analyze_stock(symbol, df, strategy=strategy)
        return sig, enriched, df

    with ThreadPoolExecutor(max_workers=min(6, max(1, len(tickers)))) as pool:
        fmap = {pool.submit(_worker, t): t for t in tickers}
        for fut in as_completed(fmap):
            raw_t = fmap[fut]
            try:
                sig, enriched, raw_df = fut.result()
                results.append(sig)
                histories[sig.ticker] = enriched
                raw_histories[sig.ticker] = raw_df
            except Exception as exc:  # noqa: BLE001
                errors.append((raw_t, str(exc)))

    results.sort(key=lambda r: (ACTION_PRIORITY.get(r.action, 9), -abs(r.score)))
    return results, histories, raw_histories, errors


def _build_equity_chart(bt: BacktestSummary) -> go.Figure:
    curve = bt.equity_curve
    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=curve["date"],
            y=curve["strategy_equity"],
            mode="lines",
            line={"color": "#38bdf8", "width": 2.4},
            name=f"策略淨值（{bt.total_return_pct:+.2f}%）",
        )
    )
    fig.add_trace(
        go.Scatter(
            x=curve["date"],
            y=curve["buy_hold_equity"],
            mode="lines",
            line={"color": "#94a3b8", "width": 1.8, "dash": "dash"},
            name=f"買進持有 Buy & Hold（{bt.buy_hold_return_pct:+.2f}%）",
        )
    )
    fig.add_hline(y=100.0, line_dash="dot", line_color="rgba(148,163,184,0.35)")
    fig.update_layout(
        title=f"{bt.ticker} 策略淨值曲線對比（起始本金 = 100）",
        height=360,
        template="plotly_dark",
        hovermode="x unified",
        margin={"l": 10, "r": 16, "t": 44, "b": 10},
        yaxis_title="淨值（起始 100）",
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "x": 0},
    )
    return fig


def _build_plotly_chart(
    signal: SignalResult,
    enriched: pd.DataFrame,
    strategy: StrategyKey,
    tw_colors: bool,
    show_bb: bool,
    show_markers: bool,
) -> go.Figure:
    up_col = "#ef4444" if tw_colors else "#22c55e"
    down_col = "#22c55e" if tw_colors else "#ef4444"

    fig = make_subplots(
        rows=3,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.04,
        row_heights=[0.58, 0.17, 0.25],
        subplot_titles=(
            f"{signal.ticker} 日 K 線與均線",
            "成交量",
            "KD9 與 RSI14 指標",
        ),
    )

    # 1. K 線
    fig.add_trace(
        go.Candlestick(
            x=enriched.index,
            open=enriched["Open"],
            high=enriched["High"],
            low=enriched["Low"],
            close=enriched["Close"],
            increasing_line_color=up_col,
            increasing_fillcolor=up_col,
            decreasing_line_color=down_col,
            decreasing_fillcolor=down_col,
            name="日 K",
        ),
        row=1,
        col=1,
    )

    # 均線
    for col_name, color, label in [
        ("MA5", "#facc15", "MA5"),
        ("MA20", "#38bdf8", "MA20"),
        ("MA60", "#c084fc", "MA60"),
    ]:
        fig.add_trace(
            go.Scatter(
                x=enriched.index,
                y=enriched[col_name],
                mode="lines",
                line={"color": color, "width": 1.4},
                name=label,
            ),
            row=1,
            col=1,
        )

    # 布林通道（選配）
    if show_bb and "BB_UPPER" in enriched.columns:
        fig.add_trace(
            go.Scatter(
                x=enriched.index,
                y=enriched["BB_UPPER"],
                mode="lines",
                line={"color": "rgba(148,163,184,0.45)", "width": 1, "dash": "dot"},
                name="布林上軌",
            ),
            row=1,
            col=1,
        )
        fig.add_trace(
            go.Scatter(
                x=enriched.index,
                y=enriched["BB_LOWER"],
                mode="lines",
                line={"color": "rgba(148,163,184,0.45)", "width": 1, "dash": "dot"},
                fill="tonexty",
                fillcolor="rgba(148,163,184,0.06)",
                name="布林下軌",
            ),
            row=1,
            col=1,
        )

    # 歷史買賣點箭頭
    if show_markers:
        markers = compute_signal_markers(enriched, strategy=strategy)
        buys = markers[markers["side"] == "BUY"]
        sells = markers[markers["side"] == "SELL"]
        if not buys.empty:
            fig.add_trace(
                go.Scatter(
                    x=buys["date"],
                    y=buys["price"],
                    mode="markers",
                    marker={
                        "symbol": "triangle-up",
                        "size": 12,
                        "color": "#4ade80",
                        "line": {"color": "#052e16", "width": 1},
                    },
                    text=buys["action"] + "：" + buys["reason"],
                    hovertemplate="%{x|%Y-%m-%d}<br>%{text}<extra></extra>",
                    name="買進訊號",
                ),
                row=1,
                col=1,
            )
        if not sells.empty:
            fig.add_trace(
                go.Scatter(
                    x=sells["date"],
                    y=sells["price"],
                    mode="markers",
                    marker={
                        "symbol": "triangle-down",
                        "size": 12,
                        "color": "#f87171",
                        "line": {"color": "#450a0a", "width": 1},
                    },
                    text=sells["action"] + "：" + sells["reason"],
                    hovertemplate="%{x|%Y-%m-%d}<br>%{text}<extra></extra>",
                    name="賣出訊號",
                ),
                row=1,
                col=1,
            )

    # 停利與停損參考線
    fig.add_hline(
        y=signal.take_profit,
        line_dash="dash",
        line_color="#4ade80",
        annotation_text=f"參考停利 {signal.take_profit:,.2f}",
        annotation_position="top left",
        row=1,
        col=1,
    )
    fig.add_hline(
        y=signal.stop_loss,
        line_dash="dash",
        line_color="#f87171",
        annotation_text=f"參考停損 {signal.stop_loss:,.2f}",
        annotation_position="bottom left",
        row=1,
        col=1,
    )

    # 2. 成交量
    vol_colors = [
        up_col if c >= o else down_col
        for o, c in zip(enriched["Open"], enriched["Close"], strict=True)
    ]
    fig.add_trace(
        go.Bar(
            x=enriched.index,
            y=enriched["Volume"],
            marker_color=vol_colors,
            opacity=0.75,
            name="成交量",
            showlegend=False,
        ),
        row=2,
        col=1,
    )

    # 3. KD + RSI
    fig.add_trace(
        go.Scatter(
            x=enriched.index,
            y=enriched["K9"],
            mode="lines",
            line={"color": "#fb923c", "width": 1.5},
            name="K9",
        ),
        row=3,
        col=1,
    )
    fig.add_trace(
        go.Scatter(
            x=enriched.index,
            y=enriched["D9"],
            mode="lines",
            line={"color": "#38bdf8", "width": 1.5},
            name="D9",
        ),
        row=3,
        col=1,
    )
    fig.add_trace(
        go.Scatter(
            x=enriched.index,
            y=enriched["RSI14"],
            mode="lines",
            line={"color": "#a78bfa", "width": 1.2, "dash": "dot"},
            name="RSI14",
        ),
        row=3,
        col=1,
    )
    fig.add_hline(
        y=80, line_dash="dot", line_color="rgba(248,113,113,0.45)", row=3, col=1
    )
    fig.add_hline(
        y=20, line_dash="dot", line_color="rgba(74,222,128,0.45)", row=3, col=1
    )

    fig.update_layout(
        height=700,
        template="plotly_dark",
        xaxis_rangeslider_visible=False,
        hovermode="x unified",
        margin={"l": 10, "r": 16, "t": 36, "b": 10},
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "x": 0},
    )
    fig.update_yaxes(range=[0, 100], row=3, col=1)
    return fig


def _results_to_csv_bytes(results: list[SignalResult]) -> bytes:
    rows = [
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
            "RSI14": r.indicators.get("RSI14"),
            "K9": r.indicators.get("K9"),
            "D9": r.indicators.get("D9"),
            "判斷依據": "；".join(r.reasons),
        }
        for r in results
    ]
    buf = io.StringIO()
    pd.DataFrame(rows).to_csv(buf, index=False)
    return buf.getvalue().encode("utf-8-sig")


def main() -> None:
    _init_session_watchlist()
    is_cloud = _is_cloud_env()

    st.title("📈 股票買賣點位判斷與自選股批次掃描")
    st.caption(
        "支援台股（輸入 2330 自動判斷上市 .TW / 上櫃 .TWO）與美股（NVDA、AAPL 等）。"
        "※ 技術指標與點位僅供學習與研究參考，不構成投資建議。"
    )

    # --- Sidebar ---
    with st.sidebar:
        st.header("⚙️ 掃描設定")
        strategy_key: StrategyKey = st.radio(
            "選擇判斷策略",
            options=list(STRATEGIES.keys()),
            format_func=lambda k: STRATEGIES[k],
            index=0,
        )

        period = st.selectbox(
            "歷史資料區間",
            options=["3mo", "6mo", "1y", "2y"],
            index=1,
            format_func=lambda p: {
                "3mo": "近 3 個月",
                "6mo": "近 6 個月",
                "1y": "近 1 年",
                "2y": "近 2 年",
            }[p],
        )

        custom_input = st.text_input(
            "臨時指定股票代號（選填）",
            placeholder="例如：2330 0050 NVDA（留空則掃描自選股）",
        )

        st.divider()
        st.subheader("🎨 顯示選項")
        only_signals = st.toggle("只顯示出現買賣訊號的標的", value=False)
        tw_colors = st.toggle("台股配色（紅漲綠跌）", value=True)
        show_bb = st.toggle("K 線圖顯示布林通道", value=True)
        show_markers = st.toggle("K 線圖顯示歷史買賣箭頭", value=True)

        if st.button("🔄 重新抓取最新報價", use_container_width=True):
            _cached_fetch.clear()
            st.rerun()

        st.divider()
        with st.expander("✎ 編輯自選股清單", expanded=False):
            edited_text = st.text_area(
                "一行一檔（# 後為註解）",
                value=st.session_state["watchlist_text"],
                height=200,
                label_visibility="collapsed",
            )
            if st.button(
                "💾 套用自選股並更新書籤網址", type="primary", use_container_width=True
            ):
                cleaned = edited_text.strip() + "\n"
                parsed = _parse_tickers(cleaned)
                st.session_state["watchlist_text"] = cleaned
                if parsed:
                    st.query_params["tickers"] = ",".join(parsed)
                else:
                    st.query_params.pop("tickers", None)
                if not is_cloud:
                    DEFAULT_WATCHLIST.write_text(cleaned, encoding="utf-8")
                    st.success(f"已儲存本機 watchlist.txt（共 {len(parsed)} 檔）！")
                else:
                    st.success(
                        f"已套用（共 {len(parsed)} 檔），"
                        "把瀏覽器網址加入書籤即可跨裝置保存！"
                    )
                st.rerun()

            if is_cloud:
                st.caption(
                    "💡 雲端模式提示：點擊套用後網址會帶入自選股（?tickers=...），"
                    "加入書籤即可跨裝置開啟同一份清單。"
                )

    # --- Determine tickers ---
    if custom_input.strip():
        tickers = _parse_tickers(custom_input)
    else:
        tickers = _parse_tickers(st.session_state["watchlist_text"])
        if not tickers and DEFAULT_WATCHLIST.exists():
            tickers = load_watchlist(DEFAULT_WATCHLIST)

    if not tickers:
        st.warning("自選股清單目前為空，請在左側邊欄新增股票代號。")
        return

    with st.spinner(f"正在掃描 {len(tickers)} 檔股票（{STRATEGIES[strategy_key]}）..."):
        results, histories, raw_histories, errors = _run_batch_scan(
            tickers, strategy_key, period
        )

    if errors:
        with st.expander(f"⚠ 有 {len(errors)} 檔標的無法取得資料", expanded=False):
            for raw_t, msg in errors:
                st.write(f"- **{raw_t}**：{msg}")

    if not results:
        st.error("本次掃描沒有成功取得任何股票資料，請確認網路連線或股票代號。")
        return

    # --- KPI Summary ---
    buy_cnt = sum(1 for r in results if "買進" in r.action)
    sell_cnt = sum(1 for r in results if "賣出" in r.action)
    hold_cnt = sum(1 for r in results if r.action == "觀望")

    c1, c2, c3, c4, c5 = st.columns([1, 1, 1, 1, 1.3])
    c1.metric("掃描總數", f"{len(results)} 檔")
    c2.metric("買進訊號", f"{buy_cnt} 檔")
    c3.metric("賣出訊號", f"{sell_cnt} 檔")
    c4.metric("觀望", f"{hold_cnt} 檔")
    with c5:
        st.write("")
        st.download_button(
            label="⬇ 下載 CSV 報表（Excel）",
            data=_results_to_csv_bytes(results),
            file_name=f"stock_signals_{strategy_key}.csv",
            mime="text/csv",
            use_container_width=True,
        )

    display_results = (
        [r for r in results if r.is_actionable] if only_signals else results
    )

    st.subheader("📋 自選股批次掃描結果")
    if not display_results:
        st.info(
            "目前篩選條件下沒有出現買賣訊號的股票，可關閉左側「只顯示買賣訊號」查看全部。"
        )
    else:
        table_df = pd.DataFrame(
            [
                {
                    "代號": r.ticker,
                    "日期": r.date,
                    "收盤價": r.latest_price,
                    "漲跌幅(%)": r.change_pct,
                    "訊號": r.action,
                    "評分": f"{r.score:+d}/{r.max_score}",
                    "支撐": r.support,
                    "壓力": r.resistance,
                    "參考停損": r.stop_loss,
                    "參考停利": r.take_profit,
                    "RSI14": r.indicators.get("RSI14"),
                    "K9": r.indicators.get("K9"),
                    "D9": r.indicators.get("D9"),
                    "判斷依據": "；".join(r.reasons),
                }
                for r in display_results
            ]
        )

        def _highlight_action(val: str) -> str:
            if "買進" in str(val):
                return (
                    "background-color: rgba(34, 197, 94, 0.22); "
                    "color: #4ade80; font-weight: bold;"
                )
            if "賣出" in str(val):
                return (
                    "background-color: rgba(239, 68, 68, 0.22); "
                    "color: #f87171; font-weight: bold;"
                )
            return "color: #94a3b8;"

        styled = table_df.style.map(_highlight_action, subset=["訊號"]).format(
            {
                "收盤價": "{:,.2f}",
                "漲跌幅(%)": "{:+.2f}%",
                "支撐": "{:,.2f}",
                "壓力": "{:,.2f}",
                "參考停損": "{:,.2f}",
                "參考停利": "{:,.2f}",
                "RSI14": "{:.1f}",
                "K9": "{:.1f}",
                "D9": "{:.1f}",
            },
            na_rep="-",
        )
        st.dataframe(styled, use_container_width=True, hide_index=True)

    # --- Interactive Detail & K-Line Chart ---
    st.divider()
    st.subheader("🔎 個股互動式 K 線圖與買賣點解析")

    result_map = {r.ticker: r for r in results}
    selected_ticker = st.selectbox(
        "選擇要檢視圖表的股票",
        options=list(result_map.keys()),
        format_func=lambda t: (
            f"{t}  ｜  {result_map[t].action}（{result_map[t].score:+d}/"
            f"{result_map[t].max_score}）  ｜  收盤 {result_map[t].latest_price:,.2f}"
        ),
    )

    sig = result_map[selected_ticker]
    enriched = histories[selected_ticker]
    raw_df = raw_histories[selected_ticker]

    tab_chart, tab_backtest = st.tabs(
        ["📊 K 線圖與買賣點位", "🧪 策略歷史回測 & 5 策略 PK"]
    )

    with tab_chart:
        m1, m2, m3, m4, m5, m6 = st.columns(6)
        m1.metric("最新收盤價", f"{sig.latest_price:,.2f}", f"{sig.change_pct:+.2f}%")
        m2.metric("目前訊號", sig.action, f"評分 {sig.score:+d}/{sig.max_score}")
        m3.metric("近 20 日支撐", f"{sig.support:,.2f}")
        m4.metric("近 20 日壓力", f"{sig.resistance:,.2f}")
        m5.metric("參考停損價", f"{sig.stop_loss:,.2f}")
        m6.metric("參考停利價", f"{sig.take_profit:,.2f}")

        fig = _build_plotly_chart(
            signal=sig,
            enriched=enriched,
            strategy=strategy_key,
            tw_colors=tw_colors,
            show_bb=show_bb,
            show_markers=show_markers,
        )
        st.plotly_chart(fig, use_container_width=True)

        st.markdown("**判斷依據與指標數值：**")
        for reason in sig.reasons:
            st.markdown(f"- {reason}")

    with tab_backtest:
        st.caption(
            "無未來函數模擬：當日收盤觸發買賣訊號後，一律於**隔日開盤價**執行進出並扣除手續費。"
            "建議在左側將歷史區間選為「近 1 年」或「近 2 年」，回測樣本更完整。"
        )
        bc1, bc2 = st.columns(2)
        fee_pct = bc1.number_input(
            "單邊手續費／滑價（%）",
            min_value=0.0,
            max_value=1.0,
            value=0.15,
            step=0.05,
        )
        stop_pct = bc2.slider(
            "固定停損保護（%，設為 0 則純依策略出場）",
            min_value=0,
            max_value=20,
            value=8,
            step=1,
        )

        fee_rate = fee_pct / 100.0
        stop_rate = stop_pct / 100.0

        bt = run_backtest(
            ticker=selected_ticker,
            df=raw_df,
            strategy=strategy_key,
            fee_rate=fee_rate,
            stop_loss_pct=stop_rate,
        )

        k1, k2, k3, k4, k5 = st.columns(5)
        k1.metric(
            "策略總報酬",
            f"{bt.total_return_pct:+.2f}%",
            f"對比買進持有 {bt.excess_return_pct:+.2f}%",
        )
        k2.metric("買進持有報酬", f"{bt.buy_hold_return_pct:+.2f}%")
        k3.metric("交易勝率", f"{bt.win_rate_pct:.1f}%")
        k4.metric(
            "交易次數",
            f"{bt.trade_count} 筆",
            f"均筆 {bt.avg_return_pct:+.2f}%",
        )
        k5.metric("最大回撤 (MDD)", f"{bt.max_drawdown_pct:.2f}%")

        st.plotly_chart(_build_equity_chart(bt), use_container_width=True)

        st.markdown("#### 🏆 5 大策略歷史績效 PK 排行榜（同一檔股票）")
        all_bts = compare_strategies(
            ticker=selected_ticker,
            df=raw_df,
            fee_rate=fee_rate,
            stop_loss_pct=stop_rate,
        )
        pk_df = pd.DataFrame(
            [
                {
                    "策略": STRATEGIES[item.strategy],
                    "策略總報酬(%)": item.total_return_pct,
                    "買進持有(%)": item.buy_hold_return_pct,
                    "超額報酬(%)": item.excess_return_pct,
                    "勝率(%)": item.win_rate_pct,
                    "交易次數": item.trade_count,
                    "最大回撤(%)": item.max_drawdown_pct,
                }
                for item in all_bts
            ]
        )
        st.dataframe(
            pk_df.style.format(
                {
                    "策略總報酬(%)": "{:+.2f}%",
                    "買進持有(%)": "{:+.2f}%",
                    "超額報酬(%)": "{:+.2f}%",
                    "勝率(%)": "{:.1f}%",
                    "最大回撤(%)": "{:.2f}%",
                }
            ),
            use_container_width=True,
            hide_index=True,
        )

        st.markdown(f"#### 📝 逐筆模擬交易明細（{bt.start_date} ～ {bt.end_date}）")
        if not bt.trades:
            st.info(
                "此期間內該策略未觸發任何完整交易，可嘗試切換其他策略或拉長歷史區間。"
            )
        else:
            trades_df = pd.DataFrame(
                [
                    {
                        "進場日": t.entry_date,
                        "進場價": t.entry_price,
                        "出場日": t.exit_date,
                        "出場價": t.exit_price,
                        "持有天數": t.holding_days,
                        "報酬率(%)": t.return_pct,
                        "出場原因": t.exit_reason,
                    }
                    for t in bt.trades
                ]
            )
            st.dataframe(
                trades_df.style.format(
                    {
                        "進場價": "{:,.2f}",
                        "出場價": "{:,.2f}",
                        "報酬率(%)": "{:+.2f}%",
                    }
                ),
                use_container_width=True,
                hide_index=True,
            )


if __name__ == "__main__":
    main()
