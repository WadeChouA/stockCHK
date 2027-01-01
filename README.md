# 台股／美股買賣點位判斷與自選股批次掃描工具

支援 **台股**（輸入 `2330` 自動判斷 `.TW` 上市或 `.TWO` 上櫃）與 **美股**（`NVDA`、`AAPL` 等），可自由切換 **3 種技術分析策略**，批次掃描自選股清單並列出買進／賣出訊號、參考支撐壓力與停損停利價位。

> ⚠ 本工具僅供技術分析學習與研究參考，不構成任何投資建議。

## 三種可切換策略
1. **`composite`（綜合技術指標評分）**：整合 MA 均線 + MACD + RSI14 + 台股 9 日 KD 綜合給分。
2. **`ma`（均線交叉策略）**：判斷 MA5 / MA20 黃金與死亡交叉，以及 MA60 季線多空排列。
3. **`kd_rsi`（KD + RSI 擺盪指標）**：判斷 9 日 KD 低檔黃金交叉／高檔死亡交叉與 RSI14 超買超賣轉折。

## 快速開始

### 1. 編輯自選股清單
直接點兩下開啟桌面 `python-dev` 資料夾內的 `watchlist.txt`，一行填寫一檔股票代號即可。

### 2. 開啟互動式網頁版（最推薦，功能最完整！）
直接點兩下資料夾內的 **`開啟互動網頁.command`**，瀏覽器會自動開啟互動式儀表板（`http://localhost:8501`）：
- 左側邊欄自由切換 3 種策略、資料區間、台股紅漲綠跌／美股綠漲紅跌、直接編輯自選股
- 支援下載 Excel 可直接開啟的 CSV 報表
- 互動式 **Plotly K 線圖**（滑鼠滾輪縮放、拖曳檢視），包含 MA5 / MA20 / MA60、布林通道、歷史買進（▲）／賣出（▼）訊號箭頭、成交量與 KD/RSI 副圖

### 3. 其他執行方式（皆已內建）
- **macOS 獨立桌面視窗 App**：點兩下 `股票買賣點掃描器.app`
- **終端機文字版**：點兩下 `掃描股票.command`

### 3. 終端機指令執行（進階）
```zsh
cd ~/Desktop/python-dev
source .venv/bin/activate
python main.py
```

### 3. 一行指令批次掃描
```zsh
# 使用綜合評分掃描 watchlist.txt
python main.py -s composite

# 切換均線交叉策略，只顯示出現買賣訊號的股票
python main.py -s ma --only-signals

# 切換 KD+RSI 策略，臨時指定幾檔股票並匯出 Excel 可開的 CSV
python main.py -s kd_rsi -t 2330 0050 NVDA AAPL -e signals.csv
```

## 開發與測試指令
```zsh
ruff check .
ruff format .
pytest -v
```
