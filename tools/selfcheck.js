// 發佈前自我檢查：啟動本機網站，用瀏覽器實際操作並檢查頁面錯誤。
// 用法：node tools/selfcheck.js   （需要 playwright；會用真實官方資料，無網路時只做離線檢查）
const { chromium } = require('playwright');
const { spawn, execSync } = require('child_process');
const path = require('path');
const ROOT = path.resolve(__dirname, '..');
const PORT = 8800 + Math.floor(Math.random() * 90);
let fails = 0;
const ok = (c, msg) => { console.log((c ? '  ✔ ' : '  ✘ ') + msg); if (!c) fails++; };

(async () => {
  const srv = spawn('python3', ['live_server.py'], { cwd: ROOT, env: { ...process.env, PORT: String(PORT) }, stdio: 'ignore' });
  await new Promise(r => setTimeout(r, 5000));
  const browser = await chromium.launch();
  try {
    for (const [label, vp] of [['桌機', { width: 1500, height: 900 }], ['手機', { width: 390, height: 800 }]]) {
      for (const start of ['/elementary/', '/elementary/#team']) {
        console.log(`\n[${label}] 開啟 ${start}`);
        const ctx = await browser.newContext({ viewport: vp, locale: 'zh-TW' });
        const pg = await ctx.newPage(); const errs = [];
        pg.on('pageerror', e => errs.push(e.message));
        await pg.goto(`http://localhost:${PORT}${start}`); await pg.waitForTimeout(7000);
        const cards = () => pg.evaluate(() => document.querySelectorAll('.card').length);
        const st = await pg.evaluate(() => document.getElementById('liveStatus').textContent);
        ok(await cards() > 0, `圖卡數 ${await cards()}`);
        ok(/已同步/.test(st), `即時同步：${st.slice(0, 30)}`);
        for (const m of ['#tabTeam', '#tabInd', '#tabTeam', '#tabInd']) {
          await pg.click(m); await pg.waitForTimeout(400);
          ok(await cards() > 0, `切換 ${m} 後圖卡數 ${await cards()}`);
        }
        for (const v of ['R', 'S', 'B', 'Q']) {
          await pg.click(`.mtab[data-v="${v}"]`); await pg.waitForTimeout(500);
        }
        await pg.click('.mtab[data-v="B"]'); await pg.waitForTimeout(600);
        ok(await pg.evaluate(() => !!document.querySelector('.bksvg')), '即時賽況籤表有繪出');
        await pg.click('#bkLv'); await pg.waitForTimeout(300);
        await pg.click('.mtab[data-v="Q"]'); await pg.waitForTimeout(300);
        await pg.click('.card .hd button.head'); await pg.waitForTimeout(300);
        ok(await pg.evaluate(() => document.querySelectorAll('.card.open').length) === 1, '卡片可展開');
        ok(errs.length === 0, '頁面無錯誤' + (errs.length ? '：' + errs.slice(0, 3).join(' / ') : ''));
        await ctx.close();
      }
    }
  } finally { await browser.close(); srv.kill(); try { execSync('rm -f ' + path.join(ROOT, 'elementary_state.json')); } catch (e) {} }
  console.log(fails ? `\n✘ 共 ${fails} 項失敗` : '\n✔ 全部通過');
  process.exit(fails ? 1 : 0);
})();
