# 換新賽事的步驟

1. 修改專案根目錄的 `event.json`（名稱、日期、場館、官方 openid、優先學校可留空 `[]`）。
2. 把主辦方賽程表 xlsx 放在專案根目錄（或上層），檔名同 `event.json` 的 `schedule_file`。
3. `python3 tools/build_event.py --check`　先驗證；有問題會列出（參賽數不符、籤表與排程對不上…）。
4. 沒問題後 `python3 tools/build_event.py`　寫入頁面。
5. `./tools/run_checks.sh`　瀏覽器實測，全部 ✔ 才打包。
6. 更新 `version.json`、`CHANGELOG.md`，打包部署。

## 支援的賽程表格式
- 籤表式 xlsx：工作表名稱「四／五／六＋男／女＋團／單／雙＋資格／會內」（如「六男單資格」）。
- 場地分配表：A 欄日期列（如「12月4日（星期五）」）、時間列、B～K 欄場地 1～10。
- 其他格式（例如「一列一場」xlsx、PDF）：先轉成上述 xlsx，或修改 `parse_bracket.py`／`parse_schedule.py`。**PDF 的版面各賽事不同，需要看到實際檔案才能寫解析規則。**

## 注意
- 官方網站對伺服器端請求，wks1／wks3 常被 Cloudflare 擋，`event.json` 的 hosts 順序以 wks2 優先；換賽事時請用真實資料實測。
- `elementary_state.json` 是執行時產生的檔案，不要放進 zip。
