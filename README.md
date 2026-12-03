# Anything to Markdown

一個輕量級、完全離線運作的 Windows 桌面小工具，採用支援淺色／深色模式切換的現代風介面（CustomTkinter）並基於 [MarkItDown](https://github.com/microsoft/markitdown)，可將拖曳進來的各類文件（PDF、Word `.docx`、Excel `.xlsx` / `.xls`、PowerPoint `.pptx`、HTML、CSV、ZIP、純文字等）快速轉換為 `.md` Markdown 檔案。

## 使用方式

1. **開啟視窗拖放**：直接雙擊執行 `dist\AnythingToMarkdown.exe`（或從 [Releases](https://github.com/sclaisc-cmd/anything_to_markdown/releases) 下載執行檔），將檔案或整個資料夾拖進視窗的拖放區，或點擊拖放區選擇檔案。
2. **淺色／深色模式切換**：點擊右上角 **「☀️ 淺色」／「🌙 深色」** 按鈕，即可即時切換外觀主題。
3. **📌 迷你懸浮模式**：點擊右上角 **「📌 迷你懸浮模式」**，視窗會縮為置頂在螢幕右下角的小型拖放框，方便一邊瀏覽檔案總管一邊直接拖檔轉換；點「展開」即可切回完整模式。
3. **直接拖到圖示**：也可以將檔案或資料夾直接拖曳到 `AnythingToMarkdown.exe` 圖示上開啟並自動轉換。
4. **輸出位置設定**：
   - 預設輸出到原檔案同一個資料夾（檔名為 `原檔名.md`）。
   - 可切換為「自訂輸出資料夾」，也可開啟「覆寫同名 .md」（關閉時會自動編號為 `檔名 (1).md`）。

## 開發與重新建置 `.exe`

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\build.ps1
```

編譯完成後會在 `dist\AnythingToMarkdown.exe` 產生單一可執行檔。

## 上傳至 GitHub

專案已附上 `.gitignore`（排除 `.venv/`、`build/`、`dist/`、`*.spec` 等檔案），只保留原始碼與測試。若要提供給他人直接下載 `.exe`，建議將編譯好的 `dist\AnythingToMarkdown.exe` 上傳至 GitHub **Releases** 頁面（避免將 80+ MB 二進位檔直接放進 Git 版本歷史）。
