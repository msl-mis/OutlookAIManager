# Outlook AI 秘書

在傳統版 Outlook 上自動分類郵件、準備回覆草稿、追蹤案件並產生早報的同仁版工具。

## 版本

| 標籤 | 內容 |
|------|------|
| v1.1 | 同仁版原始程式 |
| v1.2 | 同仁版 1.2：案件追蹤、正式回覆與內部追問草稿、一個工作日提醒、個人化學習、主管早報；新圖示（`assets/icons`） |
| v1.2.1 | 1.2 加回本機 Gemma 語氣潤飾（`phase5/actions.ps1` 呼叫 `local_ai/tone`，只套用在一般回覆草稿） |
| v1.2.2 | 修正 1.2 使用說明筆誤（1.1 誤植為 1.2） |
| v1.3（開發中） | 同仁版 AI 語氣回信（選用）：個人設定移到本機 `local_ai/tone/user.json`、寄件備份讀取限縮、中英文、設定畫面 `local_ai/setup.ps1`、AI 加購包 `local_ai/make-pack.ps1` |

## 不在這個庫裡的東西

這些檔案太大，或含有個人郵件資料，只留在各自的電腦上（見 `.gitignore`）：

- `runtime/`：內建的 PowerShell 與 Python 執行環境
- `*.exe`、`*.dll`：RUN_5、Uninstall、ACadSharp.dll 等編譯檔，以及 llama.cpp 執行檔
- AI 模型（`D:\Claude\LocalAI\models\*.gguf`）
- `local_ai/tone/pool.bin`：由寄件備份建立的加密語氣庫
- `local_ai/tone/user.json`：每人的名字、簽名檔與是否啟用 AI 語氣回信
- `local_ai/bin/`、`local_ai/models/`：AI 加購包（llama.cpp 與 Gemma 模型），由共用資料夾複製
- 各階段的 `progress.json`、`settings.json`、`daily/`、`cases.sqlite3` 等執行紀錄

要重建完整可執行的版本，請用安裝檔 `OutlookAI-Setup-x.x.exe`，再把這個庫的程式覆蓋上去。

## 每次更新怎麼記錄

```powershell
git add -A
git commit -m "1.3：這次改了什麼"
git tag -a v1.3 -m "Outlook AI 秘書 1.3"
git push --follow-tags
```
