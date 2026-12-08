#!/bin/bash
# 發佈前一鍵檢查：1) 賽程資料驗證  2) 後端語法  3) 瀏覽器實測
set -e
cd "$(dirname "$0")/.."
echo "== 1. 賽程資料驗證 =="; python3 tools/build_event.py --check
echo; echo "== 2. 後端語法 =="; python3 -c "import ast;[ast.parse(open(f).read()) for f in ('live_server.py','elementary_backend.py','tools/parse_pdf.py','tools/new_event.py','discover_backend.py','live_generic.py')];print('OK')"
echo; echo "== 3. 瀏覽器實測 =="; node tools/selfcheck.js
echo; echo "== 4. PDF 解析器回歸測試 =="; python3 tools/test_pdf.py
echo; echo "== 4b. 賽事清單自動抓取測試 =="; python3 tools/test_discover.py
echo; echo "== 5. 通用賽事頁／首頁實測 =="; node tools/selfcheck_event.js
echo; echo "== 6. 通用即時賽況籤表實測 =="; node tools/selfcheck_live.js
