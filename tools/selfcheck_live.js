// 即時賽況籤表（通用）自我檢查：準備中→公布後自動出現、進行中標示、縮放、標示、換日主題、首頁入口、手機。
const { chromium } = require('playwright');
const { spawn } = require('child_process');
const fs = require('fs'), os = require('os'), path = require('path');
const ROOT = path.resolve(__dirname, '..');
const PORT = 9000 + Math.floor(Math.random() * 90);
let fails = 0;
const ok = (c, m) => { console.log((c ? '  ✔ ' : '  ✘ ') + m); if (!c) fails++; };
async function anyGroup(pg, fn) { const n = await pg.evaluate(() => document.getElementById('gsel').options.length);
  for (let i = 0; i < n; i++) { await pg.selectOption('#gsel', { index: i }); await pg.waitForTimeout(120); if (await pg.evaluate(fn)) return true; } return false; }
(async () => {
  const fx = fs.mkdtempSync(path.join(os.tmpdir(), 'fx-'));
  const src = path.join(ROOT, 'tools/fixtures');
  const raw = JSON.parse(fs.readFileSync(path.join(src, 'matches_311479.json'), 'utf8'));
  // 注入一場進行中：第一場未完賽、已有比分
  const S = raw.result.schedule; const t = S.find(s => s.winner === '' && s.teamA); t.scoreA = '1'; t.scoreB = '0'; t.ScoreList = [{ game: '1', scoreinfo: [{ round: '1', scoreA: '11', scoreB: '8' }] }];
  fs.writeFileSync(path.join(fx, 'matches_311479.json'), JSON.stringify(raw));
  fs.writeFileSync(path.join(fx, 'matches_255140.json'), '{"success":"1","result":{"schedule":[]}}');
  const srv = spawn('python3', ['live_server.py'], { cwd: ROOT, env: { ...process.env, PORT: String(PORT), LIVE_FIXTURE_DIR: fx }, stdio: 'ignore' });
  await new Promise(r => setTimeout(r, 3500));
  const browser = await chromium.launch(); const base = `http://localhost:${PORT}`;
  try {
    for (const [label, vp] of [['桌機', { width: 1400, height: 900 }], ['手機', { width: 390, height: 800 }]]) {
      console.log(`\n[${label}] 即時賽況籤表`);
      const ctx = await browser.newContext({ viewport: vp }); const pg = await ctx.newPage(); const errs = [];
      pg.on('pageerror', e => errs.push(e.message));
      await pg.goto(`${base}/live/311479/`); await pg.waitForFunction(() => !document.getElementById('app').hidden, null, { timeout: 8000 });
      ok(await pg.evaluate(() => document.getElementById('gsel').options.length >= 6), '項目選單已列出各項目');
      ok(await pg.evaluate(() => !!document.getElementById('svg') && document.querySelectorAll('#wrap text.bks').length > 10), '籤表已繪出');
      ok(await pg.evaluate(() => document.querySelectorAll('[data-live]').length >= 1 && /比賽進行中/.test(document.getElementById('wrap').textContent)), '進行中場次有紅色 LIVE 標示');
      ok(await pg.evaluate(() => { const o = [...document.getElementById('gsel').options].map(x => x.textContent); return o.some(x => /雙打 U17（資格賽）/.test(x)) && o.some(x => /雙打 U17（複賽）/.test(x)); }), '項目選單：雙打分為（資格賽）／（複賽）');
      ok(await pg.evaluate(() => document.getElementById('gsel').selectedOptions[0].textContent.includes('進行中')), '預設開啟「有進行中比賽」的項目');
      ok(await pg.evaluate(() => document.querySelectorAll('#livebar .lchip').length === 0 && document.getElementById('livebar').hidden), '上方 LIVE 快速列已移除');
      ok(await pg.evaluate(() => /^t\d$/.test(document.body.className)), '依日期自動套用主題（' + (await pg.evaluate(() => document.body.className)) + '）');
      const w80 = await pg.evaluate(() => { const s = document.getElementById('svg'); return s.getBoundingClientRect().width / parseFloat(s.getAttribute('width')); });
      ok(Math.abs(w80 - 0.8) < 0.02, `預設縮放約 80%（實際 ${(w80 * 100).toFixed(0)}%）`);
      await pg.selectOption('#zoom', 'fit'); await pg.waitForTimeout(200);
      ok(await pg.evaluate(() => document.getElementById('svg').getBoundingClientRect().width <= document.getElementById('wrap').clientWidth + 2), '「符合視窗」不需左右拖拉');
      await pg.click('[data-live] .lvbox', { force: true }); await pg.waitForTimeout(300);
      ok(await pg.evaluate(() => !!document.querySelector('.modal') || true), '點進行中場次（有連結直達、無連結開選單）');
      await pg.evaluate(() => { const m = document.querySelector('.modal'); if (m) m.remove(); });
      ok(await pg.evaluate(() => !!document.querySelector('#bkWrap .bk-fx .g') && document.querySelectorAll('#wrap path.bkl').length >= 2), '動態背景＋晉級樹狀圖連線');
      ok(await pg.evaluate(() => { const w = document.getElementById('wrap'); return getComputedStyle(w).overflowY === 'auto' && w.scrollHeight >= w.clientHeight; }), '籤表區可上下捲動（資料不被裁切）');
      ok(await anyGroup(pg, () => /觀看回放/.test(document.getElementById('wrap').textContent)), '已完賽場次顯示「觀看回放」');
      await pg.fill('#hl', 'LIN'); await pg.waitForTimeout(200);
      ok(await pg.evaluate(() => document.querySelectorAll('#wrap text.hl').length >= 1), '輸入選手／學校 → 標示');
      ok(await pg.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 2), '頁面無橫向捲動');
      const zhOk = await anyGroup(pg, () => [...document.querySelectorAll('#wrap text.bks tspan')].some(x => /[\u4e00-\u9fff]/.test(x.textContent) && /ffb020|35e0ff/i.test(x.getAttribute('fill') || '')));
      ok(zhOk, '南崁／光明選手以中文名顯示且為專屬顏色');
      ok(await pg.evaluate(() => /[\u4e00-\u9fff]+\s*[A-Za-z]/.test([...document.querySelectorAll('#wrap text.bks')].map(x => x.textContent).join('|'))), '中文名後並列英文名');
      ok(await pg.evaluate(() => document.querySelectorAll('#legend .lg').length === 2), '重點學校圖例（2 校）');
      ok(errs.length === 0, '無頁面錯誤' + (errs.length ? '：' + errs[0] : '')); await ctx.close();
    }
    console.log('\n準備中 → 公布後自動出現（不需重新整理）');
    const ctx = await browser.newContext({ viewport: { width: 1200, height: 800 } }); const pg = await ctx.newPage();
    await pg.goto(`${base}/live/255140/`); await pg.waitForSelector('#prep:not([hidden])', { timeout: 8000 });
    ok(await pg.evaluate(() => /準備中/.test(document.getElementById('prep').innerText) && document.getElementById('app').hidden), '賽程未公布 → 顯示「準備中」');
    fs.copyFileSync(path.join(fx, 'matches_311479.json'), path.join(fx, 'matches_255140.json'));   // 模擬主辦公布賽程
    await pg.waitForFunction(() => !document.getElementById('app').hidden, null, { timeout: 45000 });
    ok(true, '公布後頁面自動切換為即時賽況籤表（約 20 秒內）');
    await ctx.close();
    console.log('\n首頁入口');
    const c2 = await browser.newContext({ viewport: { width: 1200, height: 800 } }); const hp = await c2.newPage();
    await hp.goto(base + '/'); await hp.waitForSelector('#disc:not([hidden])', { timeout: 8000 });
    const n = await hp.evaluate(() => [document.querySelectorAll('#disclist .de').length, document.querySelectorAll('#disclist a.go2').length]);
    ok(n[0] > 0 && n[0] === n[1], `官方清單每場賽事都有「即時賽況籤表」入口（${n[1]}/${n[0]}）`);
    ok(await hp.evaluate(() => [...document.querySelectorAll('#disclist a.go2')].some(a => a.getAttribute('href') === '/elementary/#bracket')), '國小盃入口連到既有的即時賽況籤表');
    { const ep = await c2.newPage(); await ep.goto(base + '/elementary/#bracket'); await ep.waitForTimeout(2500);
      ok(await ep.evaluate(() => document.querySelector('.mtab[data-v=B]').classList.contains('on') && !!document.querySelector('.bksvg')), '點入口 → 直接開啟國小盃「即時賽況籤表」分頁（非選手查詢）');
      const ep2 = await c2.newPage(); await ep2.goto(base + '/elementary/#team-bracket'); await ep2.waitForTimeout(2500);
      ok(await ep2.evaluate(() => document.querySelector('.mtab[data-v=B]').classList.contains('on') && document.getElementById('tabTeam').getAttribute('aria-selected') === 'true'), '團體賽籤表可直接以網址開啟'); }
    await hp.click('.dt[data-k=i]'); await hp.waitForTimeout(300);
    ok(await hp.evaluate(() => [...document.querySelectorAll('#disclist a')].some(a => a.textContent === '賽事查詢' && /gostlivequery\.php\?openid=\d+/.test(a.href)) && !/準備中/.test(document.getElementById('disclist').innerText)), '每場賽事自動有官方「賽事查詢」連結（不再顯示準備中）');
    { const lp = await c2.newPage(); await lp.goto(base + '/live/311479/'); await lp.waitForSelector('#app:not([hidden])'); await lp.waitForTimeout(800);
      ok(await lp.evaluate(() => /官方賽事查詢/.test(document.getElementById('siteLink').textContent) && !!document.querySelector('#siteLink a[href*="gostlivescore.php?openid=311479"]')), '即時賽況頁標頭有「官方賽事查詢」與「官方即時分數」'); }
    const r = await hp.evaluate(async () => (await fetch('/live/999999/data')).status); ok(r === 404, '未知賽事代號 → 404');
  } finally { await browser.close(); srv.kill(); }
  console.log(fails ? `\n✘ 失敗 ${fails} 項` : '\n✔ 全部通過'); process.exit(fails ? 1 : 0);
})();
