// 通用賽事頁自我檢查：首頁 registry 卡片、/e/<slug>/ 四個分頁、籤表、搜尋、無頁面錯誤（桌機＋手機）。
const { chromium } = require('playwright');
const { spawn } = require('child_process');
const path = require('path');
const ROOT = path.resolve(__dirname, '..');
const PORT = 8900 + Math.floor(Math.random() * 90);
const SLUG = process.argv[2] || 'demo-city';
let fails = 0;
const ok = (c, msg) => { console.log((c ? '  ✔ ' : '  ✘ ') + msg); if (!c) fails++; };
(async () => {
  const srv = spawn('python3', ['live_server.py'], { cwd: ROOT, env: { ...process.env, PORT: String(PORT) }, stdio: 'ignore' });
  await new Promise(r => setTimeout(r, 3500));
  const browser = await chromium.launch();
  const base = `http://localhost:${PORT}`;
  try {
    for (const [label, vp] of [['桌機', { width: 1400, height: 900 }], ['手機', { width: 390, height: 800 }]]) {
      console.log(`\n[${label}] 首頁`);
      let ctx = await browser.newContext({ viewport: vp }); let pg = await ctx.newPage(); const errs = [];
      pg.on('pageerror', e => errs.push(e.message));
      await pg.goto(base + '/'); await pg.waitForTimeout(800);
      const n = await pg.evaluate(() => [...document.querySelectorAll('.card')].filter(c => c.offsetParent).length);
      ok(n === 2, `首頁只顯示 2 張國小盃卡片（實際 ${n}）`);
      ok(await pg.evaluate(() => !document.body.innerText.includes('示範')), '隱藏賽事（示範）不出現在首頁');
      await pg.waitForSelector('#disc:not([hidden])', { timeout: 5000 }).catch(() => {});
      ok(await pg.evaluate(() => !document.getElementById('disc').hidden && document.querySelectorAll('#disclist .de').length >= 1), '首頁自動顯示官方賽事清單');
      ok(await pg.evaluate(() => /進入本站查詢/.test(document.getElementById('disclist').innerText)), '已導入的賽事（國小盃）顯示「進入本站查詢」');
      await pg.click('.dt[data-k="i"]'); await pg.waitForTimeout(200);
      ok(await pg.evaluate(() => /尚未導入本站|目前沒有國際賽|Taipei/.test(document.getElementById('disclist').innerText)), '國際賽分頁可切換');
      ok(errs.length === 0, '首頁無錯誤');
      await ctx.close();

      console.log(`[${label}] /e/${SLUG}/`);
      ctx = await browser.newContext({ viewport: vp }); pg = await ctx.newPage(); const e2 = [];
      pg.on('pageerror', e => e2.push(e.message)); pg.on('console', m => { if (m.type() === 'error') e2.push(m.text()); });
      await pg.goto(`${base}/e/${SLUG}/`); await pg.waitForFunction(() => window.__ready, null, { timeout: 8000 });
      ok(await pg.evaluate(() => document.getElementById('stats').innerText.includes('項目')), '標題統計已載入');
      // 搜尋：取第一個有姓名的選手
      const who = await pg.evaluate(() => { const j = document.title; return null; });
      const name = await pg.evaluate(async () => { const d = await (await fetch('data.json')).json(); const v = d.events[0].groups[0].v[0]; return { n: v.names[0], s: v.schools[0], t: d.events[0].title }; });
      await pg.fill('#q', name.n); await pg.waitForTimeout(500);
      const cards = await pg.evaluate(() => document.querySelectorAll('#sres .card').length);
      ok(cards >= 1, `搜尋「${name.n}」得到 ${cards} 張卡片`);
      ok(await pg.evaluate(() => /預賽 .+ 組/.test(document.getElementById('sres').innerText) && /同組對手/.test(document.getElementById('sres').innerText)), '卡片顯示預賽組別與同組對手');
      ok(await pg.evaluate(() => /預賽結束後才會顯示你的決賽路徑/.test(document.getElementById('sres').innerText)), '預賽未結束 → 不顯示決賽路徑，只顯示說明');
      ok(await pg.evaluate(() => document.querySelectorAll('#sres tbody tr').length >= 2), '卡片列出每場時間／場地／對手');
      for (const t of ['g', 'k', 'm']) {
        await pg.click(`.tab[data-t="${t}"]`); await pg.waitForTimeout(500);
      }
      await pg.click('.tab[data-t="g"]'); await pg.waitForTimeout(300);
      ok(await pg.evaluate(() => document.querySelectorAll('#gres .card').length) > 0, '預賽組別表有組別卡片');
      await pg.click('.tab[data-t="k"]'); await pg.waitForTimeout(400);
      ok(await pg.evaluate(() => !!document.getElementById('ksvg')), '決賽籤表已繪出');
      const fit = await pg.evaluate(() => { const s = document.getElementById('ksvg'); return s.getBoundingClientRect().width <= document.getElementById('kres').clientWidth + 2; });
      ok(fit, '決賽籤表預設自動符合視窗寬度');
      await pg.selectOption('#kz', '1'); await pg.waitForTimeout(200);
      ok(await pg.evaluate(() => document.getElementById('ksvg').getBoundingClientRect().width > 0), '可改縮放比例');
      await pg.fill('#q', ''); await pg.click('.tab[data-t="m"]'); await pg.waitForTimeout(400);
      ok(await pg.evaluate(() => document.querySelectorAll('#mres tbody tr').length) > 10, '場次時間表有資料');
      ok(await pg.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 2), '無橫向捲動');
      ok(e2.length === 0, '頁面無錯誤' + (e2.length ? '：' + e2.slice(0, 3).join(' / ') : ''));
      await ctx.close();
    }
    // 預賽結束後才顯示決賽路徑（以注入的假成績驗證邏輯）
    {
      const ctx = await browser.newContext({ viewport: { width: 1200, height: 900 } }); const pg = await ctx.newPage(); const e4 = [];
      pg.on('pageerror', e => e4.push(e.message));
      let probe = null;
      await pg.route('**/e/' + SLUG + '/data.json', async route => {
        const r = await route.fetch(); const d = await r.json();
        const ev = d.events.find(e => e.groups[0] && e.ko && e.ko.size >= 4) || d.events[0];
        const G = ev.groups[0]; G.m.forEach(m => { m.w = 'a'; m.sc = ['21-10', '21-12']; });
        const first = G.v[0]; probe = { n: first.names[0] || first.schools[0] };
        // 抽籤後：把名字寫進籤位 1
        ev.ko.slots[0].label = (first.names.length ? first.names.join('／') : first.schools[0]); ev.ko.slots[0].bye = false;
        await route.fulfill({ response: r, json: d });
      });
      await pg.goto(`${base}/e/${SLUG}/`); await pg.waitForFunction(() => window.__ready);
      const nm = await pg.evaluate(async () => { const d = await (await fetch('data.json')).json(); const ev = d.events.find(e => e.groups[0] && e.ko && e.ko.size >= 4) || d.events[0]; const v = ev.groups[0].v[0]; return v.names[0] || v.schools[0]; });
      await pg.fill('#q', nm); await pg.waitForTimeout(500);
      const txt = await pg.evaluate(() => document.getElementById('sres').innerText);
      ok(/預賽已結束/.test(txt), '預賽結束標示（有成績）');
      ok(/決賽路徑/.test(txt) && /籤位 1/.test(txt), '預賽結束且已抽籤 → 顯示決賽路徑（籤位 1）');
      await pg.click('.tab[data-t="g"]'); await pg.waitForTimeout(300);
      ok(await pg.evaluate(() => /排名：1\. /.test(document.getElementById('gres').innerText)), '預賽組別表顯示排名');
      ok(e4.length === 0, '注入成績情境無頁面錯誤');
      await ctx.close();
    }
    // 舊版國小盃仍可開啟
    const ctx = await browser.newContext(); const pg = await ctx.newPage(); const e3 = [];
    pg.on('pageerror', e => e3.push(e.message)); await pg.goto(base + '/elementary/'); await pg.waitForTimeout(2500);
    ok(await pg.evaluate(() => document.querySelectorAll('.card').length) > 0 && e3.length === 0, '國小盃頁仍正常（圖卡有資料、無錯誤）');
    const r = await pg.evaluate(async () => (await fetch('/e/nope/')).status); ok(r === 404, '不存在的賽事 → 404');
  } finally { await browser.close(); srv.kill(); }
  console.log(fails ? `\n✘ 失敗 ${fails} 項` : '\n✔ 全部通過'); process.exit(fails ? 1 : 0);
})();
