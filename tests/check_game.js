/* 게임 화면(docs/)을 실제 브라우저로 열어 처음부터 끝까지 진행해 보는 검사.

   node tests/check_game.js [--out 기록.json] [--only 이름]

   - 폰 화면 크기로 열고 손가락 터치로 진행한다(일부는 자동 진행 옵션 사용).
   - 화면 흐름, 이어 하기, 멈춤, 가로 화면, 재동의 거절, 결과 코드, 개발용 옵션을 확인한다.
   - --out 을 주면 진행하면서 모은 판 기록과 결과 코드를 적어 둔다(Python 쪽에서 다시 계산해 대조).
   끝나는 값: 0 = 모두 통과, 1 = 실패 있음, 2 = playwright가 없어 실행하지 못함 */

'use strict';

let playwright;
try {
  playwright = require('playwright');
} catch (e) {
  console.log('playwright가 없어 건너뜁니다');
  process.exit(2);
}
const { chromium, devices } = playwright;
const http = require('http');
const fs = require('fs');
const path = require('path');

const ROOT = path.join(__dirname, '..', 'docs');
const TYPES = {
  '.html': 'text/html; charset=utf-8', '.js': 'application/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8'
};
const PHONE = devices['iPhone 13'];
const VIEW = { width: 390, height: 664 };
// 설명 화면 전에는 화면에 나오면 안 되는 낱말
const HINTS = ['패턴', '버릇', '읽', '예측', '수반', '강화', '조형', '학습', '심리'];

const args = process.argv.slice(2);
const outFile = args.indexOf('--out') >= 0 ? args[args.indexOf('--out') + 1] : '';
const only = args.indexOf('--only') >= 0 ? args[args.indexOf('--only') + 1] : '';

const results = [];
const runs = [];
const timing = {};

function check(scenario, name, ok, detail) {
  results.push({ scenario: scenario, name: name, ok: !!ok, detail: detail === undefined ? '' : String(detail) });
}

function serve() {
  return new Promise(function (resolve) {
    const server = http.createServer(function (req, res) {
      let p = decodeURIComponent(req.url.split('?')[0]);
      if (p === '/') p = '/index.html';
      const file = path.normalize(path.join(ROOT, p));
      if (file.indexOf(ROOT) !== 0 || !fs.existsSync(file) || fs.statSync(file).isDirectory()) {
        res.writeHead(404);
        res.end('없음');
        return;
      }
      res.writeHead(200, { 'Content-Type': TYPES[path.extname(file)] || 'application/octet-stream', 'Cache-Control': 'no-store' });
      res.end(fs.readFileSync(file));
    });
    server.listen(0, '127.0.0.1', function () {
      resolve(server);
    });
  });
}

// ---------- 도우미 ----------

async function open(env, query, options) {
  options = options || {};
  const context = options.context || await env.browser.newContext({
    userAgent: PHONE.userAgent, viewport: options.viewport || VIEW, deviceScaleFactor: 1, isMobile: true, hasTouch: true
  });
  if (options.init) await context.addInitScript(options.init);
  const page = options.page || await context.newPage();
  if (!options.page) {
    page._errors = [];
    page._outside = [];
    page.on('pageerror', function (e) { page._errors.push('오류: ' + e.message); });
    page.on('console', function (m) { if (m.type() === 'error') page._errors.push('콘솔: ' + m.text()); });
    page.on('request', function (r) { if (r.url().indexOf(env.base) !== 0) page._outside.push(r.url()); });
  }
  await page.goto(env.base + '/' + query);
  return { context: context, page: page };
}

function state(page) {
  return page.evaluate(function () {
    return window.__pk ? JSON.parse(JSON.stringify(window.__pk())) : null;
  });
}

function visibleScreens(page) {
  return page.evaluate(function () {
    const out = [];
    document.querySelectorAll('.screen, .overlay').forEach(function (node) {
      if (!node.hidden && node.id) out.push(node.id.replace('screen-', '').replace('overlay-', '+'));
    });
    return out.join(' ');
  });
}

function shownText(page) {
  return page.evaluate(function () { return document.body.innerText; });
}

function hasHint(text) {
  return HINTS.filter(function (w) { return text.indexOf(w) >= 0; });
}

async function waitReady(page) {
  await page.waitForSelector('#screen-play[data-phase="ready"]', { timeout: 15000 });
}

async function touch(page, side) {
  const box = page._box || (page._box = await page.locator('#app').boundingBox());
  await page.touchscreen.tap(box.x + box.width * (side ? 0.75 : 0.25), box.y + box.height * 0.8);
}

async function kick(page, side) {
  await waitReady(page);
  await touch(page, side);
}

async function press(page, selector) {
  await page.waitForSelector(selector + ':not([disabled])', { state: 'visible', timeout: 15000 });
  await page.tap(selector);
}

async function practice(page) {
  for (let i = 0; i < 5; i++) await kick(page, i % 2);
  await page.waitForSelector('#screen-ready:not([hidden])');
}

async function playQuarter(page, shots) {
  for (let i = 0; i < shots.length; i++) await kick(page, shots[i]);
}

async function answerQuestions(page, from) {
  if (from <= 0) {
    await page.fill('#q-how', '번갈아 차다가 막히면 같은 쪽으로 찼어요.');
    await press(page, '#btn-next');
  }
  if (from <= 1) {
    await page.tap('#q-body .pick >> nth=0');
    await page.fill('#q-detail', '2쿼터쯤부터 더 잘 막는 것 같았어요.');
    await press(page, '#btn-next');
  }
  await page.tap('#q-body .pick >> nth=4');
  await press(page, '#btn-next');
  await page.waitForSelector('#screen-debrief:not([hidden])');
}

function record(name, st, code) {
  runs.push({
    name: name, pid: st.session.pid, n: st.session.n, startQ: st.session.startQ, dev: st.session.dev,
    rows: st.rows, code: code || '', session: st.session
  });
}

function noErrors(scenario, page) {
  check(scenario, '페이지 오류가 없다', page._errors.length === 0, page._errors.join(' / '));
  check(scenario, '바깥 주소로 나가는 요청이 없다', page._outside.length === 0, page._outside.join(' '));
}

const SHOTS = [0, 1, 1, 0, 1, 1, 0, 0, 0, 0, 1, 0, 1, 0, 0, 1];

// ---------- 손으로 끝까지 ----------

async function tapFlow(env) {
  const S = '손으로 끝까지';
  const { context, page } = await open(env, '?dev=1&n=4&reset=1');
  await context.grantPermissions(['clipboard-read', 'clipboard-write'], { origin: env.base });

  check(S, '처음에는 안내 화면만 보인다', await visibleScreens(page) === 'intro', await visibleScreens(page));
  let text = await shownText(page);
  check(S, '안내 화면에 골키퍼가 읽는다는 말이 없다', hasHint(text).length === 0, hasHint(text));
  check(S, '안내 화면에 필요한 내용이 있다',
    ['약 12분', '한 번에 끝까지', '조용한 곳', '수업 과제에만', '이름은 받지', '언제든', '결과 코드', '스타벅스 기프티콘', '골키퍼는 컴퓨터']
      .every(function (w) { return text.indexOf(w) >= 0; }));

  // 연습
  await page.tap('#btn-consent');
  await touch(page, 0);                       // 버튼을 누른 직후의 터치는 받지 않는다
  await page.waitForTimeout(120);
  let st = await state(page);
  check(S, '시작 직후의 터치는 슛이 되지 않는다', st.practice === 0 && st.screen === 'play', st.practice);
  await waitReady(page);
  text = await shownText(page);
  check(S, '연습 화면: 연습 표시와 누르는 법 안내', text.indexOf('연습') >= 0 && text.indexOf('왼쪽') >= 0 && hasHint(text).length === 0, hasHint(text));
  check(S, '연습 중에는 진행 막대가 안 보인다', await page.evaluate(function () {
    return getComputedStyle(document.getElementById('hud-bar')).visibility === 'hidden';
  }));
  await practice(page);
  check(S, '연습 5판: 골 3번, 선방 2번', await page.textContent('#hud-goals') === '골 3', await page.textContent('#hud-goals'));
  st = await state(page);
  check(S, '연습판은 기록에 들어가지 않는다', st.rows.length === 0 && st.session.stage === 'play');
  check(S, '연습 뒤 시작 버튼은 잠깐 잠겨 있다', await page.isDisabled('#btn-start'));

  // 본 경기
  await press(page, '#btn-start');
  await touch(page, 1);
  await page.waitForTimeout(120);
  st = await state(page);
  check(S, '쿼터 시작 직후의 터치는 슛이 되지 않는다', st.rows.length === 0, st.rows.length);
  let k = 0;
  for (let q = 1; q <= 4; q++) {
    await waitReady(page);
    check(S, q + '쿼터: 위에 쿼터 이름이 나온다', await page.textContent('#hud-quarter') === q + '쿼터');
    for (let t = 0; t < 4; t++) {
      await kick(page, SHOTS[k++]);
      if (q === 1 && t === 0) {
        await touch(page, 1);                 // 공이 날아가는 동안의 터치는 받지 않는다
        await page.waitForTimeout(60);
        st = await state(page);
        check(S, '움직이는 동안의 터치는 슛이 되지 않는다', st.rows.length === 1 && st.phase === 'anim', st.rows.length + ' ' + st.phase);
        text = await shownText(page);
        check(S, '경기 화면에 읽는다는 말이나 남은 판수가 없다', hasHint(text).length === 0 && !/판/.test(text.replace(/개발용[^\n]*/g, '')), text.replace(/\s+/g, ' '));
      }
      if (q === 2 && t === 1) {
        await waitReady(page);
        const widths = await page.evaluate(function () {
          return Array.prototype.map.call(document.querySelectorAll('#hud-bar b'), function (b) { return b.style.width; }).join(' ');
        });
        check(S, '진행 막대: 지난 쿼터는 가득, 지금 쿼터는 한 만큼', widths === '100% 50% 0% 0%', widths);
      }
    }
    await page.waitForSelector('#screen-rest:not([hidden])');
    st = await state(page);
    check(S, q + '쿼터 뒤 쉬는 화면에 그 쿼터 골 수가 나온다',
      await page.textContent('#rest-title') === q + '쿼터 끝!' && await page.textContent('#rest-goals') === '골 ' + st.goals[q - 1] + '개',
      await page.textContent('#rest-goals'));
    if (q === 1) {
      check(S, '쉬는 화면의 계속 버튼은 잠깐 잠겨 있다', await page.isDisabled('#btn-continue'));
      text = await shownText(page);
      check(S, '쉬는 화면에 읽는다는 말이 없다', hasHint(text).length === 0, hasHint(text));
      await touch(page, 0);
      st = await state(page);
      check(S, '쉬는 화면에서의 터치는 슛이 되지 않는다', st.rows.length === 4, st.rows.length);
    }
    await press(page, '#btn-continue');
  }
  st = await state(page);
  const played = st;
  check(S, '4쿼터 × 4판이 기록되었다', st.rows.length === 16, st.rows.length);
  check(S, '누른 쪽이 그대로 슛 방향으로 기록되었다',
    st.rows.map(function (r) { return r.shot; }).join('') === SHOTS.join(''), st.rows.map(function (r) { return r.shot; }).join(''));
  check(S, '판마다 필요한 항목이 모두 있다', st.rows.every(function (r) {
    return ['q', 't', 'trial', 'shot', 'keeper', 'goal', 'gk_mode', 'gk_plan', 'gk_lvl', 'p1', 'p1_hit', 'p1_lvl', 'p2', 'p2_hit', 'p2_lvl',
      'p3', 'p3_hit', 'p3_lvl', 'decided_ms', 'shown_ms', 'touch_ms', 'rt_ms', 'away'].every(function (key) { return r[key] !== undefined; });
  }));
  check(S, '골키퍼를 정한 방식: 1·4쿼터는 미리 정한 결과, 2쿼터 P1, 3쿼터 P3', st.rows.every(function (r) {
    return r.gk_mode === { 1: 'sched', 2: 'P1', 3: 'P3', 4: 'sched' }[r.q] && (r.gk_mode === 'sched' ? r.gk_lvl === '' && r.gk_plan !== '' : r.gk_lvl !== '' && r.gk_plan === '');
  }));
  check(S, '시각 기록의 순서: 방향을 정함 ≤ 화면에 나옴 ≤ 터치', st.rows.every(function (r, i) {
    return r.decided_ms <= r.shown_ms && r.shown_ms <= r.touch_ms && r.rt_ms === r.touch_ms - r.shown_ms &&
      (i === 0 || r.decided_ms >= st.rows[i - 1].touch_ms);
  }));
  const cycles = [];
  for (let i = 1; i < st.rows.length; i++) {
    if (st.rows[i].q === st.rows[i - 1].q) cycles.push(st.rows[i].shown_ms - st.rows[i - 1].touch_ms);
  }
  cycles.sort(function (a, b) { return a - b; });
  timing.cycleMedian = cycles[Math.floor(cycles.length / 2)];
  timing.cycleMax = cycles[cycles.length - 1];
  check(S, '터치부터 다음 판 준비까지 0.9초 안쪽(가운데값)', timing.cycleMedian < 900 && timing.cycleMedian >= 700, cycles.join(' '));

  // 질문
  check(S, '4쿼터 뒤에는 질문 화면으로 간다', await visibleScreens(page) === 'question', await visibleScreens(page));
  check(S, '질문 1: 적기 전에는 다음 버튼이 잠겨 있다', await page.isDisabled('#btn-next'));
  await page.fill('#q-how', '   ');
  check(S, '질문 1: 빈칸만 적으면 넘어갈 수 없다', await page.isDisabled('#btn-next'));
  text = await shownText(page);
  check(S, '질문 1 화면에 읽는다는 말이 없다', hasHint(text).length === 0, hasHint(text));
  await page.fill('#q-how', '번갈아 차다가 막히면 같은 쪽으로 찼어요.');
  await press(page, '#btn-next');
  check(S, '질문 2: 고르기 전에는 다음 버튼이 잠겨 있다', await page.isDisabled('#btn-next'));
  text = await shownText(page);
  check(S, '질문 2 화면에 읽는다는 말이 없다', hasHint(text).length === 0, hasHint(text));
  await page.tap('#q-body .pick >> nth=1');
  check(S, '질문 2: 아니오를 고르면 덧붙이는 칸이 안 보인다', !(await page.isVisible('#q-detail')) && !(await page.isDisabled('#btn-next')));
  await page.tap('#q-body .pick >> nth=0');
  check(S, '질문 2: 예를 고르면 덧붙이는 칸이 보이고, 비워 둬도 넘어갈 수 있다', await page.isVisible('#q-detail') && !(await page.isDisabled('#btn-next')));
  await page.fill('#q-detail', '2쿼터쯤부터 더 잘 막는 것 같았어요.');
  await press(page, '#btn-next');
  check(S, '질문 3: 1~7 일곱 칸이 있고 고르기 전에는 잠겨 있다',
    await page.locator('#q-body .pick').count() === 7 && await page.isDisabled('#btn-next'));
  await page.tap('#q-body .pick >> nth=4');
  await press(page, '#btn-next');

  // 설명과 재동의
  await page.waitForSelector('#screen-debrief:not([hidden])');
  check(S, '설명 화면의 선택 버튼은 잠깐 잠겨 있다', await page.isDisabled('#btn-agree') && await page.isDisabled('#btn-decline'));
  text = await shownText(page);
  check(S, '설명 화면에 실제 목적이 나온다', text.indexOf('버릇') >= 0 && text.indexOf('읽히지 않') >= 0 && text.indexOf('기프티콘') >= 0);
  await press(page, '#btn-decline');
  check(S, '기록을 빼 달라고 하면 한 번 더 묻는다', await page.isVisible('#btn-decline-yes') && !(await page.isVisible('#btn-agree')));
  st = await state(page);
  check(S, '다시 묻는 동안에는 아직 지우지 않는다', st.rows.length === 16 && st.session.stage === 'debrief');
  await press(page, '#btn-decline-no');
  check(S, '돌아가면 처음 선택으로 돌아온다', await page.isVisible('#btn-agree') && !(await page.isVisible('#btn-decline-yes')));
  await press(page, '#btn-agree');

  // 결과
  await page.waitForSelector('#screen-result:not([hidden])');
  st = await state(page);
  const code = await page.textContent('#result-code');
  record('tap', { session: st.session, rows: played.rows }, code);
  check(S, '결과 화면만 보인다', await visibleScreens(page) === 'result', await visibleScreens(page));
  check(S, '세션 기록: 끝남, 재동의, 답변', st.session.stage === 'done' && st.session.completed === 1 && st.session.reconsent === 1 &&
    st.session.answers.how.indexOf('번갈아') === 0 && st.session.answers.changed === '예' && st.session.answers.detail.indexOf('2쿼터') === 0 &&
    st.session.answers.read === 5 && st.session.endedAt >= st.session.startedAt && st.session.resumed === 0 && st.session.nAway === 0,
    JSON.stringify(st.session.answers));
  const shownGoals = await page.evaluate(function () {
    return Array.prototype.map.call(document.querySelectorAll('#result-goals strong'), function (n) { return n.textContent; }).join(' ');
  });
  const sum = played.goals.reduce(function (a, b) { return a + b; }, 0);
  check(S, '결과 화면: 쿼터별 골 수와 합계', shownGoals === played.goals.concat([sum]).join(' '), shownGoals);
  check(S, '결과 코드가 세션 기록과 같다', code === st.session.code && code.length > 21, code);
  await page.tap('#btn-copy');
  await page.waitForFunction(function () { return document.getElementById('copy-msg').textContent !== ''; });
  check(S, '코드 복사: 복사했다는 안내가 나온다', (await page.textContent('#copy-msg')).indexOf('복사했어요') === 0, await page.textContent('#copy-msg'));
  check(S, '코드 복사: 실제로 복사된다', await page.evaluate(function () { return navigator.clipboard.readText(); }) === code);

  // 끝낸 뒤 다시 열기
  for (const query of ['?dev=1&n=4', '?dev=1']) {
    await open(env, query, { context: context, page: page });
    await page.waitForSelector('#screen-result:not([hidden])');
    check(S, '끝낸 뒤 다시 열면(' + query + ') 결과 화면만 보인다',
      await visibleScreens(page) === 'result' && await page.textContent('#result-code') === code &&
      (await page.textContent('#result-title')).indexOf('이미') === 0, await visibleScreens(page));
  }
  await page.keyboard.press('ArrowLeft');
  await touch(page, 0);
  st = await state(page);
  check(S, '끝낸 뒤에는 다시 할 수 없다', st.screen === 'result' && st.rows.length === 0);
  noErrors(S, page);
  await context.close();
}

// ---------- 이어 하기 ----------

async function resumeFlow(env) {
  const S = '이어 하기';
  const { context, page } = await open(env, '?dev=1&n=4&reset=1');
  const again = async function () {
    await open(env, '?dev=1&n=4', { context: context, page: page });
    check(S, '다시 열면 이어 하기 화면이 나온다', await visibleScreens(page) === 'resume', await visibleScreens(page));
    await press(page, '#btn-resume');
  };
  await page.tap('#btn-consent');
  await kick(page, 0);
  await kick(page, 1);

  // 연습 도중
  await again();
  await waitReady(page);
  let st = await state(page);
  check(S, '연습 도중에 끊기면 연습을 처음부터 다시 한다', st.practice === 0 && st.session.stage === 'practice' && st.session.resumed === 1, st.practice);
  await practice(page);
  await press(page, '#btn-start');

  // 쿼터 도중
  await kick(page, 1);
  await kick(page, 1);
  await waitReady(page);
  const before = await state(page);
  await again();
  await waitReady(page);
  st = await state(page);
  check(S, '쿼터 도중에 끊기면 멈춘 판부터 이어진다', st.rows.length === 2 && st.screen === 'play' && await page.textContent('#hud-quarter') === '1쿼터');
  check(S, '이어 한 뒤의 판 기록이 끊기기 전과 똑같다', JSON.stringify(st.rows) === JSON.stringify(before.rows));
  check(S, '이어 한 뒤에도 골 수가 맞다', JSON.stringify(st.goals) === JSON.stringify(before.goals) &&
    await page.textContent('#hud-goals') === '골 ' + before.goals[0], await page.textContent('#hud-goals'));
  check(S, '다시 계산한 골키퍼 방향이 적어 둔 것과 같다', st.session.replayMismatch === 0, st.session.replayMismatch);
  await kick(page, 0);
  st = await state(page);
  check(S, '이어 한 다음 판은 3번째 판이고 시각이 이어진다', st.rows.length === 3 && st.rows[2].t === 3 && st.rows[2].shown_ms > st.rows[1].touch_ms);
  await kick(page, 0);
  await page.waitForSelector('#screen-rest:not([hidden])');
  st = await state(page);
  check(S, '이어 한 첫 판에만 화면 이탈 표시가 남는다', st.rows.map(function (r) { return r.away; }).join('') === '0010',
    st.rows.map(function (r) { return r.away; }).join(''));

  // 쉬는 화면
  await again();
  check(S, '쉬는 화면에서 끊기면 쉬는 화면으로 돌아온다',
    await visibleScreens(page) === 'rest' && await page.textContent('#rest-title') === '1쿼터 끝!', await visibleScreens(page));
  await press(page, '#btn-continue');
  await waitReady(page);
  check(S, '쉬는 화면 다음은 2쿼터 첫 판', await page.textContent('#hud-quarter') === '2쿼터' && (await state(page)).rows.length === 4);
  await playQuarter(page, [1, 0, 0, 1]);
  await press(page, '#btn-continue');
  await playQuarter(page, [1, 1, 0, 1]);
  await press(page, '#btn-continue');
  await playQuarter(page, [0, 1, 0]);

  // 마지막 쿼터 도중, 그리고 마지막 쉬는 화면
  await again();
  await waitReady(page);
  check(S, '4쿼터 도중에도 이어진다', await page.textContent('#hud-quarter') === '4쿼터' && (await state(page)).rows.length === 15);
  await kick(page, 1);
  await page.waitForSelector('#screen-rest:not([hidden])');
  const played = await state(page);
  await again();
  check(S, '마지막 쉬는 화면에서 끊겨도 그 화면으로 돌아온다',
    await visibleScreens(page) === 'rest' && await page.textContent('#rest-title') === '4쿼터 끝!', await page.textContent('#rest-title'));
  await press(page, '#btn-continue');

  // 질문 도중
  await page.fill('#q-how', '번갈아 차다가 막히면 같은 쪽으로 찼어요.');
  await press(page, '#btn-next');
  await again();
  st = await state(page);
  check(S, '질문 도중에 끊기면 그 질문부터 이어지고 앞의 답은 남아 있다',
    await visibleScreens(page) === 'question' && (await page.textContent('#q-step')).indexOf('2 / 3') >= 0 && st.session.answers.how.indexOf('번갈아') === 0,
    await page.textContent('#q-step'));
  await answerQuestions(page, 1);

  // 설명 화면
  await again();
  check(S, '설명 화면에서 끊기면 설명 화면으로 돌아온다', await visibleScreens(page) === 'debrief', await visibleScreens(page));
  await press(page, '#btn-agree');
  await page.waitForSelector('#screen-result:not([hidden])');
  st = await state(page);
  check(S, '이어 한 횟수가 세션 기록에 남는다', st.session.resumed === 7, st.session.resumed);
  check(S, '끊겼다 이어도 16판이 모두 남고 결과 코드가 나온다', st.rows.length === 16 && st.session.code.length > 21, st.rows.length);
  check(S, '적어 둔 기록에서 되살린 판 기록이 원래 기록과 똑같다', JSON.stringify(st.rows) === JSON.stringify(played.rows));
  record('resume', st, st.session.code);

  // 적어 둔 기록이 깨진 경우
  const second = await open(env, '?dev=1&n=4&reset=1', { context: context, page: page });
  await second.page.tap('#btn-consent');
  await practice(page);
  await press(page, '#btn-start');
  await playQuarter(page, [0, 1]);
  await waitReady(page);
  await page.evaluate(function () { localStorage.setItem('pk1dev.t1', localStorage.getItem('pk1dev.t1') + ',엉뚱한글'); });
  await again();
  await waitReady(page);
  st = await state(page);
  check(S, '적어 둔 기록 끝이 깨져 있으면 읽을 수 있는 데까지만 살린다', st.rows.length === 2, st.rows.length);
  await kick(page, 0);
  await waitReady(page);
  await again();
  await waitReady(page);
  st = await state(page);
  check(S, '깨진 부분을 버린 뒤에 찬 판은 다시 열어도 남아 있다', st.rows.length === 3 && st.session.replayMismatch === 0, st.rows.length);
  await page.evaluate(function () {
    localStorage.setItem('pk1dev.t2', localStorage.getItem('pk1dev.t1'));
  });
  await again();
  await waitReady(page);
  st = await state(page);
  check(S, '덜 끝난 쿼터 뒤에 적힌 기록은 쓰지 않고 지운다',
    st.rows.length === 3 && await page.evaluate(function () { return localStorage.getItem('pk1dev.t2'); }) === null, st.rows.length);
  await page.goto(env.base + '/css/style.css');     // 게임 화면을 벗어난 뒤에 고친다(벗어날 때 세션 기록을 다시 적으므로)
  await page.evaluate(function () { localStorage.setItem('pk1dev.session', '{깨진 기록'); });
  await open(env, '?dev=1&n=4', { context: context, page: page });
  check(S, '세션 기록이 깨져 있으면 처음 화면에서 새로 시작한다', await visibleScreens(page) === 'intro', await visibleScreens(page));
  noErrors(S, page);
  await context.close();
}

// ---------- 멈춤과 가로 화면 ----------

async function pauseFlow(env) {
  const S = '멈춤과 가로 화면';
  const { context, page } = await open(env, '?dev=1&n=6&reset=1');
  await page.tap('#btn-consent');
  await practice(page);
  await press(page, '#btn-start');
  await kick(page, 0);
  await waitReady(page);

  // 다른 창으로 나감
  await page.evaluate(function () { window.dispatchEvent(new Event('blur')); });
  let st = await state(page);
  check(S, '화면을 벗어나면 멈춤 화면이 덮인다', st.paused && st.phase === 'wait' && await page.isVisible('#overlay-pause'));
  await touch(page, 1);
  await page.keyboard.press('ArrowRight');
  st = await state(page);
  check(S, '멈춘 동안에는 슛이 되지 않는다', st.rows.length === 1, st.rows.length);
  await press(page, '#btn-unpause');
  await touch(page, 1);
  await page.waitForTimeout(120);
  st = await state(page);
  check(S, '계속을 누른 직후의 터치는 슛이 되지 않는다', st.rows.length === 1 && !st.paused, st.rows.length);
  await kick(page, 1);
  await kick(page, 0);
  st = await state(page);
  check(S, '멈췄다 이어 한 판에 화면 이탈 표시가 남고 다음 판에는 없다',
    st.rows[0].away === 0 && st.rows[1].away === 1 && st.rows[2].away === 0 && st.session.nAway === 1,
    st.rows.map(function (r) { return r.away; }).join(''));

  // 움직이는 도중에 나감
  await waitReady(page);
  await touch(page, 0);
  await page.evaluate(function () {
    Object.defineProperty(document, 'hidden', { value: true, configurable: true });
    document.dispatchEvent(new Event('visibilitychange'));
  });
  await page.waitForTimeout(1300);
  st = await state(page);
  check(S, '움직이는 도중에 나가면 그 판은 끝나고 다음 판에서 멈춰 있다', st.rows.length === 4 && st.paused && st.phase === 'wait', st.rows.length + ' ' + st.phase);
  await page.evaluate(function () {
    Object.defineProperty(document, 'hidden', { value: false, configurable: true });
    document.dispatchEvent(new Event('visibilitychange'));
  });
  st = await state(page);
  check(S, '돌아와도 계속을 누르기 전에는 멈춰 있다', st.paused && await page.isVisible('#overlay-pause'));
  await press(page, '#btn-unpause');
  await kick(page, 1);
  st = await state(page);
  check(S, '돌아와서 찬 판에 화면 이탈 표시가 남는다', st.rows[4].away === 1 && st.session.nAway === 2, st.rows[4].away);

  // 가로로 돌림
  await waitReady(page);
  await page.setViewportSize({ width: VIEW.height, height: VIEW.width });
  await page.waitForFunction(function () { return window.__pk().rotated; });
  st = await state(page);
  check(S, '가로로 돌리면 세로로 돌리라는 화면이 덮이고 멈춘다', st.phase === 'wait' && await page.isVisible('#overlay-rotate'));
  await page.keyboard.press('ArrowLeft');
  st = await state(page);
  check(S, '가로인 동안에는 슛이 되지 않는다', st.rows.length === 5, st.rows.length);
  await page.setViewportSize(VIEW);
  await page.waitForFunction(function () { return !window.__pk().rotated; });
  page._box = null;
  await kick(page, 0);
  st = await state(page);
  check(S, '세로로 돌아오면 이어지고 그 판에 화면 이탈 표시가 남는다',
    st.rows.length === 6 && st.rows[5].away === 1 && !(await page.isVisible('#overlay-rotate')), st.rows.length);

  // 자판으로도 찰 수 있다(컴퓨터에서 확인할 때)
  await page.waitForSelector('#btn-continue:not([disabled])');
  await page.tap('#btn-continue');
  await waitReady(page);
  await page.keyboard.press('ArrowLeft');
  await waitReady(page);
  await page.keyboard.press('ArrowRight');
  st = await state(page);
  check(S, '화살표 자판으로도 찰 수 있다', st.rows.length === 8 && st.rows[6].shot === 0 && st.rows[7].shot === 1);

  // 한 손가락을 화면에 대고 있는 채로 다른 손가락으로 차기(양손 엄지로 잡았을 때)
  await waitReady(page);
  const cdp = await context.newCDPSession(page);
  const box = await page.locator('#app').boundingBox();
  const left = { x: Math.round(box.x + box.width * 0.2), y: Math.round(box.y + box.height * 0.85), id: 1 };
  const right = { x: Math.round(box.x + box.width * 0.8), y: Math.round(box.y + box.height * 0.85), id: 2 };
  await cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [left] });
  await waitReady(page);
  await cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [left, right] });
  await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
  st = await state(page);
  check(S, '한 손가락을 대고 있어도 다른 손가락의 터치로 찰 수 있다',
    st.rows.length === 10 && st.rows[8].shot === 0 && st.rows[9].shot === 1, st.rows.length);

  // 뒤로 가기
  await waitReady(page);
  await page.goBack().catch(function () {});
  await page.waitForTimeout(200);
  st = await state(page);
  check(S, '뒤로 가기를 눌러도 나가지 않고 멈춤 화면이 뜬다', st !== null && st.paused && st.rows.length === 10, st && st.rows.length);
  noErrors(S, page);
  await context.close();
}

// ---------- 재동의 거절 ----------

async function declineFlow(env) {
  const S = '재동의 거절';
  const { context, page } = await open(env, '?dev=1&n=4&auto=1&speed=0&decline=1&reset=1');
  await page.waitForSelector('#screen-result:not([hidden])', { timeout: 30000 });
  const st = await state(page);
  const code = await page.textContent('#result-code');
  check(S, '판 기록이 들어 있지 않은 짧은 코드가 나온다', code.length === 21 && code === st.session.code, code);
  check(S, '기록을 지웠다는 안내가 나온다', (await page.textContent('#result-note')).indexOf('지웠어요') >= 0 && (await page.textContent('#result-note')).indexOf('기프티콘') >= 0);
  const left = await page.evaluate(function () {
    const keys = [];
    for (let i = 0; i < localStorage.length; i++) keys.push(localStorage.key(i));
    return keys.sort().join(' ');
  });
  check(S, '이 기기에 적어 둔 판 기록이 지워졌다', left === 'pk1dev.session' && st.rows.length === 0, left);
  check(S, '세션 기록에서 답변과 기기 정보가 지워졌다',
    st.session.reconsent === 0 && st.session.completed === 1 && st.session.answers.how === '' && st.session.answers.changed === '' &&
    st.session.answers.read === 0 && st.session.info === null && st.session.goals === null, JSON.stringify(st.session.answers));
  runs.push({ name: 'decline', pid: st.session.pid, n: st.session.n, startQ: 1, dev: 1, rows: [], code: code, session: st.session });
  await open(env, '?dev=1&n=4', { context: context, page: page });
  await page.waitForSelector('#screen-result:not([hidden])');
  check(S, '다시 열어도 같은 코드와 안내만 보인다',
    await page.textContent('#result-code') === code && await page.isVisible('#result-note') && !(await page.isVisible('#result-goals')));
  noErrors(S, page);
  await context.close();
}

// ---------- 자동 진행 ----------

async function autoRun(env, name, query, expectRows, timeout) {
  const S = '자동 진행 ' + name;
  const { context, page } = await open(env, query);
  await page.waitForSelector('#screen-result:not([hidden])', { timeout: timeout || 60000 });
  const st = await state(page);
  const code = st.session.code;
  check(S, '끝까지 가고 판수가 맞다', st.rows.length === expectRows && st.session.stage === 'done' && st.session.completed === 1, st.rows.length);
  check(S, '판 번호가 1부터 빠짐없이 이어진다', st.rows.every(function (r, i) { return r.trial === i + 1; }));
  check(S, '3쿼터와 4쿼터의 골 수가 같다', st.goals[2] === st.goals[3], st.goals.join(' '));
  record(name, st, code);
  noErrors(S, page);
  await context.close();
  return st;
}

async function autoFlows(env) {
  let st = await autoRun(env, 'full', '?auto=1&speed=0&reset=1', 600, 180000);
  check('자동 진행 full', '600판이면 결과 코드는 261글자', st.session.code.length === 261, st.session.code.length);
  check('자동 진행 full', '1쿼터는 30판마다 선방이 정확히 15번', [0, 30, 60, 90, 120].every(function (from) {
    return st.rows.slice(from, from + 30).filter(function (r) { return r.goal === 0; }).length === 15;
  }));
  check('자동 진행 full', '개발용으로 표시된다', st.session.dev === 1 && st.session.n === 150);
  for (const kind of ['alt', 'llrr', 'wsls', 'left']) {
    st = await autoRun(env, kind, '?auto=' + kind + '&n=30&speed=0&reset=1', 120);
  }
  check('자동 진행 left', '왼쪽으로만 차면 3쿼터에서 거의 다 막힌다', st.goals[2] <= 2, st.goals.join(' '));
  st = await autoRun(env, 'q3', '?q=3&n=8&auto=1&speed=0&reset=1', 16);
  check('자동 진행 q3', '3쿼터부터 시작하면 3·4쿼터만 하고 코드는 만들지 않는다',
    st.rows[0].q === 3 && st.rows[15].q === 4 && st.session.code === '', st.session.code);
}

// ---------- 실제 주소(개발용 옵션 없이) ----------

async function plainStart(env) {
  const S = '옵션 없이 열기';
  const { context, page } = await open(env, '');
  check(S, '개발용 표시와 확인용 기능이 없다', await page.evaluate(function () { return window.__pk === undefined; }) && !(await page.isVisible('#dev-badge')));
  await page.tap('#btn-consent');
  await practice(page);
  await press(page, '#btn-start');
  await playQuarter(page, [0, 1, 1]);
  await waitReady(page);
  const saved = await page.evaluate(function () {
    const s = JSON.parse(localStorage.getItem('pk1.session'));
    return { n: s.n, dev: s.dev, stage: s.stage, pid: s.pid, trials: localStorage.getItem('pk1.t1').split(',').length, ua: s.info.ua.length > 0, storage: s.info.storage };
  });
  check(S, '쿼터당 150판이고 개발용이 아니다', saved.n === 150 && saved.dev === 0 && saved.stage === 'play', JSON.stringify(saved));
  check(S, '판을 찰 때마다 이 기기에 적어 둔다', saved.trials === 3 && saved.storage === 1, saved.trials);
  check(S, '참여자 ID는 8글자', /^[A-HJ-NP-Z][A-HJ-NP-Z2-9]{7}$/.test(saved.pid), saved.pid);
  check(S, '진행 막대가 150판 기준으로 찬다', await page.evaluate(function () {
    return document.querySelector('#hud-bar b').style.width;
  }) === '2%');
  const text = await shownText(page);
  check(S, '경기 화면에 개발용 문구가 없다', text.indexOf('개발용') < 0 && hasHint(text).length === 0, text.replace(/\s+/g, ' '));
  await open(env, '', { context: context, page: page });
  check(S, '다시 열면 이어 하기 화면이 나온다', await visibleScreens(page) === 'resume', await visibleScreens(page));
  await open(env, '?dev=1', { context: context, page: page });
  check(S, '개발용 주소는 실제 진행 기록과 따로 논다', await visibleScreens(page) === 'intro', await visibleScreens(page));
  noErrors(S, page);
  await context.close();
}

// ---------- 저장소를 쓸 수 없는 브라우저 ----------

async function noStorage(env) {
  const S = '저장소 없음';
  const { context, page } = await open(env, '?dev=1&n=4&auto=1&speed=0', {
    init: function () {
      Storage.prototype.setItem = function () { throw new Error('저장소를 쓸 수 없음'); };
    }
  });
  await page.waitForSelector('#screen-result:not([hidden])', { timeout: 30000 });
  const st = await state(page);
  check(S, '저장소를 못 써도 끝까지 가고 코드가 나온다', st.rows.length === 16 && st.session.code.length > 21 && st.session.info.storage === 0, st.rows.length);
  record('nostorage', st, st.session.code);
  noErrors(S, page);
  await context.close();
}

// ---------- 작은 화면 ----------

async function smallScreen(env) {
  const S = '작은 화면';
  for (const view of [{ width: 320, height: 480 }, { width: 360, height: 560 }, { width: 430, height: 800 }, { width: 820, height: 1100 }]) {
    const tag = view.width + '×' + view.height;
    const { context, page } = await open(env, '?dev=1&n=4&reset=1', { viewport: view });
    check(S, tag + ': 안내 화면의 시작 버튼이 화면 안에 있다', await page.evaluate(function () {
      const r = document.getElementById('btn-consent').getBoundingClientRect();
      return r.top >= 0 && r.bottom <= window.innerHeight && r.width > 200;
    }));
    await page.tap('#btn-consent');
    await waitReady(page);
    const layout = await page.evaluate(function () {
      const rect = function (id) { return document.getElementById(id).getBoundingClientRect(); };
      const app = rect('app'), goal = rect('goal'), ball = rect('ball'), keeper = rect('keeper'), hud = document.querySelector('.hud').getBoundingClientRect();
      return {
        goalInside: goal.left >= app.left && goal.right <= app.right && goal.top >= hud.bottom,
        ballInside: ball.bottom <= app.bottom && ball.top > goal.bottom,
        keeperInGoal: keeper.left >= goal.left && keeper.right <= goal.right && keeper.top >= goal.top - 1,
        noScroll: document.documentElement.scrollHeight <= window.innerHeight && document.documentElement.scrollWidth <= window.innerWidth
      };
    });
    check(S, tag + ': 골대·골키퍼·공이 화면 안에 겹치지 않게 놓인다',
      layout.goalInside && layout.ballInside && layout.keeperInGoal && layout.noScroll, JSON.stringify(layout));
    await kick(page, 0);
    await page.waitForTimeout(330);
    const flown = await page.evaluate(function () {
      const rect = function (id) { return document.getElementById(id).getBoundingClientRect(); };
      const goal = rect('goal'), ball = rect('ball'), keeper = rect('keeper'), app = rect('app');
      const mid = ball.left + ball.width / 2;
      return { ballInGoal: mid > goal.left && mid < goal.left + goal.width / 2 && ball.top > goal.top && ball.bottom < goal.bottom + 2,
        keeperOnScreen: keeper.left >= app.left - 1 && keeper.right <= app.right + 1, label: document.getElementById('label').textContent };
    });
    check(S, tag + ': 찬 공이 골대 왼쪽 안으로 가고 결과 글자가 나온다',
      flown.ballInGoal && flown.keeperOnScreen && (flown.label === '골!' || flown.label === '선방'), JSON.stringify(flown));
    noErrors(S, page);
    await context.close();
  }
}

// ---------- 실행 ----------

const SCENARIOS = [
  ['tap', tapFlow], ['resume', resumeFlow], ['pause', pauseFlow], ['decline', declineFlow],
  ['auto', autoFlows], ['plain', plainStart], ['nostorage', noStorage], ['small', smallScreen]
];

(async function () {
  const server = await serve();
  const env = { base: 'http://127.0.0.1:' + server.address().port, browser: await chromium.launch() };
  const crashed = [];
  const chosen = SCENARIOS.filter(function (s) { return !only || s[0] === only; });
  const runOne = async function (s) {
    try {
      await s[1](env);
    } catch (e) {
      crashed.push(s[0] + ': ' + (e && e.message ? e.message.split('\n')[0] : e));
    }
  };
  // 시간을 재는 검사는 혼자 돌리고, 나머지는 한꺼번에 돌린다
  const first = chosen.filter(function (s) { return s[0] === 'tap'; });
  const rest = chosen.filter(function (s) { return s[0] !== 'tap'; });
  for (const s of first) await runOne(s);
  await Promise.all(rest.map(runOne));
  await env.browser.close();
  server.close();

  const failed = results.filter(function (r) { return !r.ok; });
  if (outFile) fs.writeFileSync(outFile, JSON.stringify({ runs: runs, timing: timing, checks: results.length, failed: failed, crashed: crashed }));
  failed.forEach(function (r) {
    console.log('실패 [' + r.scenario + '] ' + r.name + (r.detail ? ' → ' + r.detail.slice(0, 300) : ''));
  });
  crashed.forEach(function (c) { console.log('중단 ' + c); });
  if (timing.cycleMedian) console.log('터치부터 다음 판 준비까지: 가운데값 ' + timing.cycleMedian + 'ms, 최대 ' + timing.cycleMax + 'ms');
  if (failed.length || crashed.length) {
    console.log('게임 화면 검사: ' + results.length + '건 중 실패 ' + failed.length + '건, 중단 ' + crashed.length + '건');
    process.exit(1);
  }
  console.log('게임 화면 검사: ' + results.length + '건 모두 통과');
})();
