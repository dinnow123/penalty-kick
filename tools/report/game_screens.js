// 보고서 그림 1의 재료: 지금 게임 파일(docs/)의 화면을 폰 크기로 찍는다.
//
//   node tools/report/game_screens.js data/report/shots
//
// 실제 주소와 같은 화면(개발용 글자 없이)을 찍으려고 옵션 없이 연다. 저장 주소는 비워서 내보내므로
// 아무 기록도 올라가지 않는다. 찍은 사진은 tools/report/make_figures.py 가 나란히 붙여 그림 1로 만든다.
const fs = require('fs');
const path = require('path');
const { chromium, devices } = require('playwright');
const { serveGame, VERSION } = require(path.join(__dirname, '..', '..', 'tests', 'site.js'));

const OUT = path.resolve(process.argv[2] || path.join('data', 'report', 'shots'));

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const server = await serveGame('');
  const base = 'http://127.0.0.1:' + server.address().port;
  const browser = await chromium.launch();
  const d = devices['iPhone 13'];
  const context = await browser.newContext({
    userAgent: d.userAgent, viewport: { width: 390, height: 700 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true
  });
  const page = await context.newPage();
  const outside = [];
  page.on('request', r => { if (r.url().indexOf(base) !== 0) outside.push(r.url()); });
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  const cdp = await context.newCDPSession(page);
  const fingers = (type, points) => cdp.send('Input.dispatchTouchEvent', {
    type, touchPoints: points.map(p => ({ x: Math.round(p.x), y: Math.round(p.y), id: 1 }))
  });
  const shot = async name => { await page.screenshot({ path: path.join(OUT, name + '.png') }); };

  await page.goto(base + '/');
  await page.waitForSelector('#screen-intro:not([hidden])');
  await shot('a_intro');
  // 안내 화면에서 동의한다는 말을 친 모습
  await page.fill('#consent-input', '동의합니다');
  await page.waitForSelector('#btn-consent:not([disabled])');
  await page.waitForTimeout(900);
  await shot('b_consent');
  await page.tap('#btn-consent');

  const box = await page.locator('#app').boundingBox();
  const ready = () => page.waitForSelector('#screen-play[data-phase="ready"]', { timeout: 15000 });
  const swipe = async side => {
    const a = { x: box.x + box.width * 0.5, y: box.y + box.height * 0.75 };
    const dx = side ? 70 : -70;
    await fingers('touchStart', [a]);
    await fingers('touchMove', [{ x: a.x + dx * 0.4, y: a.y - 8 }]);
    await fingers('touchMove', [{ x: a.x + dx, y: a.y - 20 }]);
    await fingers('touchEnd', []);
  };
  await ready();
  await page.waitForTimeout(500);
  await shot('c_practice');
  for (let i = 0; i < 5; i++) { await ready(); await page.waitForTimeout(450); await swipe(i % 2); }
  await page.waitForSelector('#btn-start:not([disabled])', { timeout: 15000 });
  await shot('d_ready');
  await page.tap('#btn-start');
  // 본 경기: 몇 판 찬 뒤의 모습(e_play)과 골(f_goal)·선방(g_save) 순간
  let gotGoal = false, gotSave = false, n = 0;
  const sides = [1, 0, 0, 1, 1, 0, 1, 0, 0, 1, 0, 1, 1, 0];
  while (n < sides.length && !(gotGoal && gotSave && n >= 9)) {
    await ready();
    await page.waitForTimeout(450);
    if (n === 7) await shot('e_play');
    await swipe(sides[n]);
    n += 1;
    await page.waitForTimeout(430);
    const label = (await page.textContent('#label')).trim();
    if (label === '골!' && !gotGoal && n > 7) { gotGoal = true; await shot('f_goal'); }
    if (label === '선방' && !gotSave && n > 7) { gotSave = true; await shot('g_save'); }
  }
  const hud = await page.textContent('#hud-goals');
  console.log(JSON.stringify({ version: VERSION, out: OUT, kicks: n, hud, gotGoal, gotSave, outside, errors }));
  await browser.close();
  server.close();
  if (!gotGoal || !gotSave || outside.length || errors.length) process.exit(1);
})().catch(e => { console.error('실패', e.message); process.exit(1); });
