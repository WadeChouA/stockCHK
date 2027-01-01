# 免費部署到雲端教學（GitHub + Streamlit Community Cloud）

完成以下 3 個步驟（約 3 分鐘），就能獲得一個免費網址，讓 **Windows、Mac、iPhone、Android** 打開瀏覽器就能直接掃描股票，完全免安裝 Python！

---

## 步驟 1：把程式上傳到 GitHub（二選一）

### 方法 A：完全不用指令（網頁拖拉上傳，最簡單！）
1. 登入（或免費註冊）[GitHub](https://github.com)。
2. 點擊右上角 **`+`** → **New repository**：
   - **Repository name** 填 `stock-scanner`（可自訂）
   - 選擇 **Public**（免費版 Streamlit Cloud 可直接讀取，也可以選 Private）
   - 點擊 **Create repository**
3. 在建立完成的新頁面中，點選 **`uploading an existing file`**。
4. 在您電腦的 `桌面/python-dev` 資料夾裡，將 **`stock-scanner-cloud.zip`** 點兩下解壓縮，會出現 `stock-scanner-cloud` 資料夾。
5. 打開 `stock-scanner-cloud` 資料夾，**全選裡面的所有檔案與資料夾**，直接拖拉到 GitHub 網頁的上傳框中。
6. 等檔案列表跑完後，按下方綠色按鈕 **`Commit changes`** 即可！

> 💡 備註：隱藏資料夾 `.streamlit` 在 macOS Finder 預設看不見，若要一起拖拉可按 `⌘ + Shift + .` 顯示（即使沒上傳 `.streamlit`，程式仍可正常運作，只是預設主題不同）。

### 方法 B：使用終端機 Git 推送（適合熟悉 Git 的使用者）
在 GitHub 建立好空的 repository 後，於終端機執行：
```zsh
cd ~/Desktop/python-dev
git remote add origin https://github.com/<你的帳號>/stock-scanner.git
git push -u origin main
```
（本資料夾已設定好 `.gitignore`，會自動忽略 `.venv`、`.app` 與本機暫存檔。）

---

## 步驟 2：一鍵免費上線到 Streamlit Community Cloud
1. 前往 [https://share.streamlit.io](https://share.streamlit.io)，點 **Continue with GitHub** 登入並授權。
2. 點擊右上角 **Create app** → **Deploy a public app from GitHub**（或選擇您的私有 repo）。
3. 依序填入：
   - **Repository**：選剛剛建立的 `stock-scanner`
   - **Branch**：`main`
   - **Main file path**：填入 `web_app.py`
   - **App URL（選填）**：可幫自己的網址取一個好記的名字
4. 點擊 **Deploy!**，等待約 1～2 分鐘自動安裝套件，就會開啟您的專屬雲端股票掃描網址！

---

## 步驟 3：跨裝置保存個人自選股小技巧
1. 打開您的雲端網址後，點左側欄的 **✎ 編輯自選股清單**。
2. 輸入您常看的股票代號（如 `2330`、`0050`、`NVDA`），點擊 **💾 套用自選股並更新書籤網址**。
3. 瀏覽器網址列會自動變成類似 `https://xxx.streamlit.app/?tickers=2330,0050,NVDA`。
4. 把這個網址**加入書籤（或加到手機主畫面）**，以後無論換哪台電腦或手機點開書籤，都會直接載入您自己的自選股清單！

> ※ 提醒：本工具僅供技術指標學習與研究參考，不構成任何投資建議。
