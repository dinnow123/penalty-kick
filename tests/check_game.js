/* 게임 화면(docs/)을 실제 브라우저로 열어 처음부터 끝까지 진행해 보는 검사.

   node tests/check_game.js [--out 기록.json] [--only 이름]

   - 폰 화면 크기로 열고 손가락으로 밀어서(공을 왼쪽·오른쪽으로) 진행한다(일부는 자동 진행 옵션 사용).
   - 화면 흐름, 이어 하기, 멈춤, 가로 화면, 재동의 거절, 결과 코드, 개발용 옵션을 확인한다.
   - 기록 올리기는 가짜 저장 주소(tests/fake_sheets.js: 서버 코드를 가짜 시트 위에서 돌림)로 확인한다:
     정상, 연결 끊김, 답이 안 옴, 이어 하기, 기록 빼기.
   - --out 을 주면 진행하면서 모은 판 기록과 결과 코드, 가짜 시트의 CSV를 적어 둔다(Python 쪽에서 다시 계산해 대조).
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
const fs = require('fs');

const { loadServer, startEndpoint } = require('./fake_sheets.js');
// docs/ 를 내보내는 서버. 주소를 주면 설정 파일의 저장 주소를 그 주소로, 안 주면 빈 값으로 바꿔서 내보낸다.
const { VERSION, serveGame: serve } = require('./site.js');

const PHONE = devices['iPhone 13'];
const VIEW = { width: 390, height: 664 };
// 설명 화면 전에는 화면에 나오면 안 되는 낱말
const HINTS = ['패턴', '버릇', '읽', '예측', '수반', '강화', '조형', '학습', '심리'];
// 하나만 예외다: 안내 화면에 무엇을 위한 것인지 밝히는 문장(2026-12-05 사용자 요청)
const ABOUT = '이 실험은 학습심리학 과제를 위한 실험입니다.';
// 설명 화면과 결과 화면에 나와야 하는 부탁
const QUIET = '아직 참여하지 않은 친구에게는 게임 내용을 말하지 말아 주세요';

const args = process.argv.slice(2);
const outFile = args.indexOf('--out') >= 0 ? args[args.indexOf('--out') + 1] : '';
const only = args.indexOf('--only') >= 0 ? args[args.indexOf('--only') + 1] : '';

const results = [];
const runs = [];
const sheets = [];     // 가짜 시트에서 내려받은 CSV(Python 쪽에서 읽어 본다)
const timing = {};

function check(scenario, name, ok, detail) {
  results.push({ scenario: scenario, name: name, ok: !!ok, detail: detail === undefined ? '' : String(detail) });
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
    const allowed = [env.base].concat(env.point ? env.point.origins : []);
    page._errors = [];
    page._outside = [];
    page.on('pageerror', function (e) { page._errors.push('오류: ' + e.message); });
    page.on('console', function (m) { if (m.type() === 'error') page._errors.push('콘솔: ' + m.text()); });
    page.on('request', function (r) {
      if (!allowed.some(function (a) { return r.url().indexOf(a) === 0; })) page._outside.push(r.url());
    });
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

// 손가락으로 하는 일은 브라우저에 터치 신호를 직접 보내서 흉내 낸다.
async function fingers(page, type, points) {
  const cdp = page._cdp || (page._cdp = await page.context().newCDPSession(page));
  await cdp.send('Input.dispatchTouchEvent', { type: type, touchPoints: points.map(function (p) {
    return { x: Math.round(p.x), y: Math.round(p.y), id: p.id || 1 };
  }) });
}

async function spot(page, fx, fy) {
  const box = page._box || (page._box = await page.locator('#app').boundingBox());
  return { x: box.x + box.width * fx, y: box.y + box.height * fy };
}

// 밀어서 차기. side: 0 = 왼쪽으로, 1 = 오른쪽으로. from: 손가락을 대는 자리(화면 너비·높이에 대한 비율. 기본은 공 근처)
async function swipe(page, side, from) {
  const a = await spot(page, from ? from.x : 0.5, from ? from.y : 0.75);
  const dx = side ? 70 : -70;
  await fingers(page, 'touchStart', [a]);
  await fingers(page, 'touchMove', [{ x: a.x + dx * 0.4, y: a.y - 8 }]);
  await fingers(page, 'touchMove', [{ x: a.x + dx, y: a.y - 20 }]);
  await fingers(page, 'touchEnd', []);
}

// 밀지 않고 누르기만 한다(왼쪽 절반이나 오른쪽 절반을).
async function touch(page, side) {
  const a = await spot(page, side ? 0.75 : 0.25, 0.8);
  await page.touchscreen.tap(a.x, a.y);
}

async function kick(page, side) {
  await waitReady(page);
  await swipe(page, side);
}

// 손가락이 지나간 자리의 하얀 선: 두 번 그려질 때까지 기다린 뒤 색이 칠해진 점의 수를 센다(all: 전체, box: 주어진 네모 안).
async function trailInk(page, box) {
  const off = await spot(page, 0, 0);
  return page.evaluate(function (arg) {
    return new Promise(function (done) {
      requestAnimationFrame(function () {
        requestAnimationFrame(function () {
          const canvas = document.getElementById('trail');
          const ratio = canvas.width / canvas.getBoundingClientRect().width;
          const data = canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data;
          const out = { all: 0, box: 0, white: true };
          for (let y = 0; y < canvas.height; y++) {
            for (let x = 0; x < canvas.width; x++) {
              const i = (y * canvas.width + x) * 4;
              if (!data[i + 3]) continue;
              out.all += 1;
              // 색은 또렷한 점에서만 본다(아주 옅은 점은 색 값이 정확히 돌아오지 않는다)
              if (data[i + 3] >= 128 && (data[i] < 250 || data[i + 1] < 250 || data[i + 2] < 250)) out.white = false;
              const px = x / ratio + arg.off.x, py = y / ratio + arg.off.y;
              if (arg.box && px >= arg.box.x && px <= arg.box.x + arg.box.w && py >= arg.box.y && py <= arg.box.y + arg.box.h) out.box += 1;
            }
          }
          done(out);
        });
      });
    });
  }, { box: box || null, off: off });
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

// lossy: 저장 주소를 일부러 고장 낸 검사에서는 브라우저가 남기는 "연결 실패" 알림을 오류로 치지 않는다
function noErrors(scenario, page, lossy) {
  const errors = page._errors.filter(function (e) {
    return !(lossy && /^콘솔: (Failed to load resource|Access to (fetch|XMLHttpRequest) at)/.test(e));
  });
  check(scenario, '페이지 오류가 없다', errors.length === 0, errors.join(' / '));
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
  check(S, '안내 화면에 무엇을 위한 것인지 밝히는 문장이 한 번 나온다', text.split(ABOUT).length === 2, text.split(ABOUT).length - 1);
  check(S, '안내 화면에 골키퍼가 읽는다는 말이 없다', hasHint(text.replace(ABOUT, '')).length === 0, hasHint(text.replace(ABOUT, '')));
  check(S, '안내 화면에 필요한 내용이 있다',
    ['소요시간은 약 15분 예상합니다', '중간에 끊어져도 기록이 남으니 다시 진행하셔도 됩니다', '멈춘 곳부터 이어집니다',
      '가능하다면 연속 진행 바랍니다', '본 실험에서 사용된 데이터는 철저하게 관리하겠습니다', '정답은 없습니다',
      '본인의 계산, 판단, 기억 혹은 직감을 이용하여 진행하시면 됩니다', '조용한 곳', '수업 과제에만', '이름은 받지', '언제든', '결과 코드',
      '스타벅스 기프티콘', '골키퍼는 컴퓨터', '밀어서', '인식은 민 방향으로 됩니다', '오입력에 유의',
      '이 실험으로 예상되는 위험은 없습니다', '손이나 눈이 조금 피로할 수 있으니 쿼터 사이에 쉬어 가며 진행하세요']
      .every(function (w) { return text.indexOf(w) >= 0; }));

  // 연습
  await page.tap('#btn-consent');
  await swipe(page, 0);                       // 버튼을 누른 직후의 밀기는 받지 않는다
  await page.waitForTimeout(120);
  let st = await state(page);
  check(S, '시작 직후에 민 것은 슛이 되지 않는다', st.practice === 0 && st.screen === 'play', st.practice);
  await waitReady(page);
  text = await shownText(page);
  check(S, '연습 화면: 연습 표시와 차는 법 안내', text.indexOf('연습') >= 0 && text.indexOf('왼쪽') >= 0 && text.indexOf('밀어서') >= 0 &&
    text.indexOf('인식은 민 방향으로') >= 0 && text.indexOf('오입력에 유의') >= 0 && hasHint(text).length === 0, hasHint(text));
  await page.waitForTimeout(150);
  check(S, '공 양옆에 미는 방향을 알려 주는 화살표가 있다', await page.evaluate(function () {
    const rect = function (id) { return document.getElementById(id).getBoundingClientRect(); };
    const ball = rect('ball'), left = rect('arrow-left'), right = rect('arrow-right'), app = rect('app');
    const level = function (r) { return Math.abs((r.top + r.bottom) / 2 - (ball.top + ball.bottom) / 2) < 2; };
    return left.width > 10 && left.right < ball.left && right.left > ball.right && left.left > app.left && right.right < app.right &&
      level(left) && level(right) && getComputedStyle(document.getElementById('arrow-left')).opacity === '0.5';
  }));
  // 그냥 누르기, 위로만 밀기는 슛이 아니다
  await touch(page, 0);
  await touch(page, 1);
  let a = await spot(page, 0.5, 0.75);
  check(S, '손가락을 대기 전에는 하얀 선이 없다', (await trailInk(page)).all === 0);
  await fingers(page, 'touchStart', [a]);
  await fingers(page, 'touchMove', [{ x: a.x + 4, y: a.y - 60 }]);
  await fingers(page, 'touchMove', [{ x: a.x + 17, y: a.y - 140 }]);
  let ink = await trailInk(page, { x: a.x - 20, y: a.y - 150, w: 60, h: 160 });
  check(S, '손가락이 지나간 자리에 하얀 선이 그려진다', ink.box > 200 && ink.all === ink.box && ink.white, JSON.stringify(ink));
  await fingers(page, 'touchEnd', []);
  await page.waitForTimeout(450);
  ink = await trailInk(page);
  check(S, '하얀 선은 곧 사라진다', ink.all === 0, JSON.stringify(ink));
  st = await state(page);
  check(S, '그냥 누르거나 위로만 민 것은 슛이 되지 않는다', st.practice === 0 && st.phase === 'ready', st.practice + ' ' + st.phase);
  check(S, '밀지 않고 손을 떼면 화살표가 움직여 미는 방향을 알려 준다', await page.evaluate(function () {
    return document.getElementById('pitch').classList.contains('nudge') &&
      getComputedStyle(document.getElementById('arrow-left')).animationName === 'nudge-left';
  }));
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
  await swipe(page, 1);
  await page.waitForTimeout(120);
  st = await state(page);
  check(S, '쿼터 시작 직후에 민 것은 슛이 되지 않는다', st.rows.length === 0, st.rows.length);
  let k = 0;
  for (let q = 1; q <= 4; q++) {
    await waitReady(page);
    check(S, q + '쿼터: 위에 쿼터 이름이 나온다', await page.textContent('#hud-quarter') === q + '쿼터');
    for (let t = 0; t < 4; t++) {
      await kick(page, SHOTS[k++]);
      if (q === 1 && t === 0) {
        await swipe(page, 1);                 // 공이 날아가는 동안에 민 것은 받지 않는다
        await page.waitForTimeout(60);
        st = await state(page);
        check(S, '움직이는 동안에 민 것은 슛이 되지 않는다', st.rows.length === 1 && st.phase === 'anim', st.rows.length + ' ' + st.phase);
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
      await swipe(page, 0);
      st = await state(page);
      check(S, '쉬는 화면에서 민 것은 슛이 되지 않는다', st.rows.length === 4, st.rows.length);
    }
    await press(page, '#btn-continue');
  }
  st = await state(page);
  const played = st;
  check(S, '4쿼터 × 4판이 기록되었다', st.rows.length === 16, st.rows.length);
  check(S, '민 쪽이 그대로 슛 방향으로 기록되었다',
    st.rows.map(function (r) { return r.shot; }).join('') === SHOTS.join(''), st.rows.map(function (r) { return r.shot; }).join(''));
  check(S, '판마다 필요한 항목이 모두 있다', st.rows.every(function (r) {
    return ['q', 't', 'trial', 'shot', 'keeper', 'goal', 'gk_mode', 'gk_plan', 'gk_lvl', 'p1', 'p1_hit', 'p1_lvl', 'p2', 'p2_hit', 'p2_lvl',
      'p3', 'p3_hit', 'p3_lvl', 'decided_ms', 'shown_ms', 'touch_ms', 'rt_ms', 'away'].every(function (key) { return r[key] !== undefined; });
  }));
  check(S, '골키퍼를 정한 방식: 1·4쿼터는 미리 정한 결과, 2쿼터 P1, 3쿼터 P3', st.rows.every(function (r) {
    return r.gk_mode === { 1: 'sched', 2: 'P1', 3: 'P3', 4: 'sched' }[r.q] && (r.gk_mode === 'sched' ? r.gk_lvl === '' && r.gk_plan !== '' : r.gk_lvl !== '' && r.gk_plan === '');
  }));
  check(S, '시각 기록의 순서: 방향을 정함 ≤ 화면에 나옴 ≤ 참', st.rows.every(function (r, i) {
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
  check(S, '차고 나서 다음 판 준비까지 0.9초 안쪽(가운데값)', timing.cycleMedian < 900 && timing.cycleMedian >= 700, cycles.join(' '));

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
  check(S, '설명 화면에 다른 사람에게 말하지 말아 달라는 부탁이 있다', text.indexOf(QUIET) >= 0);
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
  check(S, '결과 화면에 다른 사람에게 말하지 말아 달라는 부탁이 있다', (await shownText(page)).indexOf(QUIET) >= 0);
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
      (await page.textContent('#result-title')).indexOf('이미') === 0 && (await shownText(page)).indexOf(QUIET) >= 0, await visibleScreens(page));
  }
  await page.keyboard.press('ArrowLeft');
  await swipe(page, 0);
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
  await swipe(page, 1);
  await page.keyboard.press('ArrowRight');
  st = await state(page);
  check(S, '멈춘 동안에는 슛이 되지 않는다', st.rows.length === 1, st.rows.length);
  await press(page, '#btn-unpause');
  await swipe(page, 1);
  await page.waitForTimeout(120);
  st = await state(page);
  check(S, '계속을 누른 직후에 민 것은 슛이 되지 않는다', st.rows.length === 1 && !st.paused, st.rows.length);
  await kick(page, 1);
  await kick(page, 0);
  st = await state(page);
  check(S, '멈췄다 이어 한 판에 화면 이탈 표시가 남고 다음 판에는 없다',
    st.rows[0].away === 0 && st.rows[1].away === 1 && st.rows[2].away === 0 && st.session.nAway === 1,
    st.rows.map(function (r) { return r.away; }).join(''));

  // 움직이는 도중에 나감
  await waitReady(page);
  await swipe(page, 0);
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
  const box = await page.locator('#app').boundingBox();
  const left = { x: box.x + box.width * 0.2, y: box.y + box.height * 0.85, id: 1 };
  const right = { x: box.x + box.width * 0.8, y: box.y + box.height * 0.85, id: 2 };
  const moved = function (p, dx) { return { x: p.x + dx, y: p.y - 10, id: p.id }; };
  await fingers(page, 'touchStart', [left]);
  await fingers(page, 'touchMove', [moved(left, -60)]);
  st = await state(page);
  check(S, '어디에 댔는지가 아니라 민 방향으로 찬다(왼쪽 손가락)', st.rows.length === 9 && st.rows[8].shot === 0 && st.fingers === 1, st.rows.length);
  await waitReady(page);
  await fingers(page, 'touchMove', [moved(left, 60)]);
  await page.waitForTimeout(60);
  st = await state(page);
  check(S, '한 번 찬 손가락은 떼기 전에는 다시 차지 못한다', st.rows.length === 9 && st.phase === 'ready', st.rows.length + ' ' + st.phase);
  await fingers(page, 'touchStart', [moved(left, 60), right]);
  await fingers(page, 'touchMove', [moved(left, 60), moved(right, 60)]);
  await fingers(page, 'touchEnd', []);
  st = await state(page);
  check(S, '한 손가락을 대고 있어도 다른 손가락으로 밀어 찰 수 있다',
    st.rows.length === 10 && st.rows[9].shot === 1 && st.fingers === 0, st.rows.length);

  // 대는 자리와 미는 방향이 반대여도 민 방향으로 찬다. 위쪽으로 비스듬히 밀어도 된다.
  await waitReady(page);
  let at = await spot(page, 0.85, 0.6);                    // 오른쪽 끝에 대고 왼쪽 위로
  await fingers(page, 'touchStart', [at]);
  await fingers(page, 'touchMove', [{ x: at.x - 45, y: at.y - 120 }]);
  await fingers(page, 'touchEnd', []);
  await waitReady(page);
  at = await spot(page, 0.12, 0.9);                        // 왼쪽 끝에 대고 오른쪽으로
  await fingers(page, 'touchStart', [at]);
  await fingers(page, 'touchEnd', []);
  st = await state(page);
  check(S, '대기만 하고 뗀 것은 슛이 아니다', st.rows.length === 11, st.rows.length);
  await fingers(page, 'touchStart', [at]);
  await fingers(page, 'touchEnd', []);
  await fingers(page, 'touchStart', [at]);
  await fingers(page, 'touchMove', [{ x: at.x + 30, y: at.y }]);
  st = await state(page);
  check(S, '대는 자리와 상관없이 민 방향으로 찬다', st.rows.length === 12 && st.rows[10].shot === 0 && st.rows[11].shot === 1,
    st.rows.slice(10).map(function (r) { return r.shot; }).join(''));
  await fingers(page, 'touchEnd', []);
  // 쉬는 화면으로 넘어갔다(쿼터당 6판). 다음 쿼터에서 이어서 본다.
  await press(page, '#btn-continue');

  // 공이 준비되기 전에 대고 있던 손가락: 준비된 뒤에 민 거리만 친다
  await waitReady(page);
  await swipe(page, 0);
  at = await spot(page, 0.5, 0.75);
  await fingers(page, 'touchStart', [at]);                 // 공이 날아가는 동안에 대고
  await fingers(page, 'touchMove', [{ x: at.x + 50, y: at.y }]);   // 미리 오른쪽으로 밀어 둔다
  st = await state(page);
  check(S, '공이 준비되기 전에 민 것은 슛이 되지 않는다', st.rows.length === 13 && st.phase === 'anim', st.rows.length + ' ' + st.phase);
  await waitReady(page);
  await fingers(page, 'touchMove', [{ x: at.x + 58, y: at.y }]);   // 준비된 뒤에 조금 움직인 것으로는 차지 않는다
  st = await state(page);
  check(S, '준비되기 전에 움직인 거리는 치지 않는다', st.rows.length === 13, st.rows.length);
  await fingers(page, 'touchMove', [{ x: at.x + 20, y: at.y }]);   // 준비된 자리(오른쪽 50)에서 왼쪽으로 30
  st = await state(page);
  check(S, '대고 기다리던 손가락으로 준비된 뒤에 밀면 찬다', st.rows.length === 14 && st.rows[13].shot === 0, st.rows.length);
  await fingers(page, 'touchEnd', []);

  // 뒤로 가기
  await waitReady(page);
  await page.goBack().catch(function () {});
  await page.waitForTimeout(200);
  st = await state(page);
  check(S, '뒤로 가기를 눌러도 나가지 않고 멈춤 화면이 뜬다', st !== null && st.paused && st.rows.length === 14, st && st.rows.length);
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
  check(S, '기록을 뺀 사람의 결과 화면에도 말하지 말아 달라는 부탁이 있다', (await shownText(page)).indexOf(QUIET) >= 0);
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

// ---------- 기록 올리기 ----------

/* 가짜 저장 주소와, 그 주소를 설정에 넣어 내보내는 게임 서버를 띄운다.
   (브라우저 검사 도구의 요청 가로채기를 쓰면 창을 닫아도 끝까지 보내는 방식의 요청이 멈춰 버려서, 서버 쪽에서 바꿔 내보낸다.) */
async function syncSite(env) {
  const server = loadServer();
  const point = await startEndpoint(server);
  const site = await serve(point.address);
  return {
    base: 'http://127.0.0.1:' + site.address().port, browser: env.browser, point: point, book: server.book,
    close: function () {
      site.close();
      point.close();
    }
  };
}

function syncState(page) {
  return page.evaluate(function () { return window.__pk().sync; });
}

async function waitSynced(page) {
  await page.waitForFunction(function () {
    const s = window.__pk().sync;
    return s.pending === 0 && !s.busy;
  }, null, { timeout: 30000 });
}

// 연달아 실패해서 다시 보내기를 쉬게 될 때까지 기다린다
async function waitGaveUp(page, point) {
  await page.waitForFunction(function () { return window.__pk().sync.failed >= 31; }, null, { timeout: 30000 });
  let seen = -1;
  while (seen !== point.count) {
    seen = point.count;
    await page.waitForTimeout(250);
  }
}

function setHidden(page, hidden) {
  return page.evaluate(function (value) {
    Object.defineProperty(document, 'hidden', { value: value, configurable: true });
    document.dispatchEvent(new Event('visibilitychange'));
  }, hidden);
}

function goOnline(page) {
  return page.evaluate(function () { window.dispatchEvent(new Event('online')); });
}

async function waitUploads(page, book, count) {
  for (let i = 0; i < 200 && book.records('uploads').length < count; i++) await page.waitForTimeout(50);
}

function same(a, b) {
  return String(a) === String(b);
}

// 시트의 판 기록이 화면에서 나온 판 기록과 같은가(밀렸다가 올라가면 쿼터 순서가 바뀌어 있을 수 있으므로 판 번호 순으로 본다)
function sheetMatches(book, st) {
  const got = book.records('trials').filter(function (r) { return r.pid === st.session.pid; })
    .sort(function (a, b) { return Number(a.trial) - Number(b.trial); });
  return got.length === st.rows.length && got.every(function (r, i) {
    const row = st.rows[i];
    return same(r.trial, row.trial) && same(r.q, row.q) && same(r.t, row.t) && r.shot === 'LR'.charAt(row.shot) &&
      r.keeper === 'LR'.charAt(row.keeper) && same(r.goal, row.goal) && r.p1 === 'LR'.charAt(row.p1) && r.p3_lvl === row.p3_lvl &&
      r.gk_mode === row.gk_mode && r.gk_lvl === row.gk_lvl && same(r.shown_ms, row.shown_ms) && same(r.rt_ms, row.rt_ms) &&
      same(r.away, row.away) && same(r.dev, 1);
  });
}

function keep(name, book) {
  sheets.push({ name: name, trials: book.csv('trials'), sessions: book.csv('sessions') });
}

async function syncNormal(env) {
  const S = '올리기: 정상';
  const site = await syncSite(env);
  const point = site.point;
  const book = site.book;
  const { context, page } = await open(site, '?auto=1&speed=0&n=30&reset=1');
  await page.waitForSelector('#screen-result:not([hidden])', { timeout: 60000 });
  await waitSynced(page);
  const st = await state(page);
  const uploads = book.records('uploads');
  check(S, '쿼터가 끝날 때마다 한 번, 다 끝나고 한 번 올린다',
    uploads.map(function (u) { return u.kind + u.q; }).join(' ') === 'quarter1 quarter2 quarter3 quarter4 finish' &&
    uploads.slice(0, 4).every(function (u) { return same(u.added, 30) && same(u.duplicate, 0); }),
    uploads.map(function (u) { return u.kind + u.q + ':' + u.added; }).join(' '));
  check(S, '시트의 판 기록 120줄이 화면의 기록과 같다', sheetMatches(book, st), book.records('trials').length);
  const row = book.records('sessions')[0] || {};
  check(S, '세션 기록 한 줄: 끝남, 재동의, 답변, 결과 코드, 쿼터별 골 수',
    book.records('sessions').length === 1 && row.pid === st.session.pid && same(row.completed, 1) && same(row.reconsent, 1) &&
    row.q_how === '(자동 진행)' && row.q_changed === '아니오' && row.q_changed_detail === '' && same(row.q_read, 4) &&
    row.code === st.session.code && row.code.length > 21 &&
    [1, 2, 3, 4].every(function (q) { return same(row['goals_q' + q], st.goals[q - 1]); }), JSON.stringify(row));
  check(S, '세션 기록: 판수, 개발용 표시, 기기 정보, 시각',
    same(row.n_per_quarter, 30) && same(row.dev, 1) && row.version === VERSION && String(row.ua).indexOf('iPhone') >= 0 &&
    same(row.screen_w, 390) && same(row.storage, 1) && same(row.resumed, 0) && same(row.seq, 5) &&
    /^20\d\d-\d\d-\d\dT/.test(row.started_at) && String(row.ended_at) >= String(row.started_at), JSON.stringify(row));
  check(S, '미리 묻는 요청 없이, 글 형식 text/plain으로, 쿠키 없이 보낸다', point.problems.length === 0 && point.posts().length === 5, point.problems.join(' / '));
  check(S, '답은 넘겨받은 다른 주소에서 읽는다', point.requests.filter(function (r) { return r.at === 'echo' && r.method === 'GET'; }).length === 5);
  check(S, '시트에 수식으로 읽힐 글이 들어가지 않았다', book.problems.length === 0, book.problems.join(' / '));
  let sy = await syncState(page);
  check(S, '5건을 모두 보냈고 남은 것이 없다', sy.on && sy.sent === 5 && sy.pending === 0 && sy.failed === 0 && sy.dropped === 0, JSON.stringify(sy));
  check(S, '무엇을 넘겼는지 세션에 적어 둔다', JSON.stringify(st.session.up) === '{"q1":1,"q2":1,"q3":1,"q4":1,"end":1}', JSON.stringify(st.session.up));
  check(S, '다 보내면 못 보낸 목록이 비워진다', await page.evaluate(function () { return localStorage.getItem('pk1dev.outbox'); }) === null);
  check(S, '개발용 결과 화면에 올리기 상태가 보인다', (await page.textContent('#dev-sync')).indexOf('모두 올라감(5건)') >= 0, await page.textContent('#dev-sync'));
  await open(site, '?auto=1&speed=0&n=30', { context: context, page: page });
  await page.waitForSelector('#screen-result:not([hidden])');
  await page.waitForTimeout(300);
  sy = await syncState(page);
  check(S, '끝낸 뒤 다시 열어도 또 올리지 않는다', book.records('uploads').length === 5 && sy.pending === 0 && sy.sent === 0, book.records('uploads').length);
  record('sync', st, st.session.code);
  keep('sync', book);
  noErrors(S, page);
  await context.close();
  site.close();
}

async function syncOutage(env) {
  const S = '올리기: 연결 끊김';
  const site = await syncSite(env);
  const point = site.point;
  const book = site.book;
  point.mode = 'down';
  const { context, page } = await open(site, '?auto=1&speed=0&n=30&reset=1');
  await page.waitForSelector('#screen-result:not([hidden])', { timeout: 60000 });
  const st = await state(page);
  check(S, '저장 주소가 죽어 있어도 끝까지 가고 결과 코드가 나온다', st.rows.length === 120 && st.session.code.length > 21 && st.session.completed === 1);
  await waitGaveUp(page, point);
  let sy = await syncState(page);
  check(S, '못 보낸 5건이 남아 있다', sy.pending === 5 && sy.sent === 0 && sy.error !== '', JSON.stringify(sy));
  check(S, '연달아 실패하면 다시 보내기를 쉰다', sy.failed === 31 && !sy.busy, sy.failed);
  check(S, '시트에는 아무것도 없다', book.sheets.length === 0);
  const boxed = await page.evaluate(function () { return JSON.parse(localStorage.getItem('pk1dev.outbox')); });
  check(S, '못 보낸 것은 이 기기에 적어 둔다',
    boxed.map(function (b) { return b.kind + (b.trials ? b.trials.q : ''); }).join(' ') === 'quarter1 quarter2 quarter3 quarter4 finish' &&
    boxed[0].trials.rows.length === 30, boxed.length);
  check(S, '개발용 결과 화면에 대기 중이라고 보인다', (await page.textContent('#dev-sync')).indexOf('5건 대기 중') >= 0, await page.textContent('#dev-sync'));

  // 창을 닫았다가 다시 연 것처럼
  await open(site, '?auto=1&speed=0&n=30', { context: context, page: page });
  await page.waitForSelector('#screen-result:not([hidden])');
  await waitGaveUp(page, point);
  sy = await syncState(page);
  check(S, '다시 열면 못 보낸 것을 또 보내 본다', sy.pending === 5 && sy.failed === 31 && book.sheets.length === 0, JSON.stringify(sy));
  point.mode = 'ok';
  await goOnline(page);
  await waitSynced(page);
  sy = await syncState(page);
  const uploads = book.records('uploads');
  check(S, '연결이 돌아오면 밀린 것이 모두 올라간다',
    sy.sent === 5 && uploads.map(function (u) { return u.kind + u.q; }).sort().join(' ') === 'finish quarter1 quarter2 quarter3 quarter4',
    uploads.map(function (u) { return u.kind + u.q; }).join(' '));
  check(S, '시트의 판 기록이 화면의 기록과 같다', sheetMatches(book, st), book.records('trials').length);
  const row = book.records('sessions')[0] || {};
  check(S, '세션 기록이 끝난 상태로 남는다', same(row.completed, 1) && same(row.reconsent, 1) && row.code === st.session.code && same(row.seq, 5), JSON.stringify(row));
  check(S, '다 보내면 못 보낸 목록이 비워진다', await page.evaluate(function () { return localStorage.getItem('pk1dev.outbox'); }) === null);
  record('sync-outage', st, st.session.code);
  keep('sync-outage', book);
  noErrors(S, page, true);
  await context.close();
  site.close();
}

async function syncFlaky(env) {
  const S = '올리기: 오락가락';
  const site = await syncSite(env);
  const point = site.point;
  const book = site.book;
  const tries = {};
  // 요청마다 네 번은 서로 다르게 실패하고 다섯 번째에 된다. 네 번째는 처리는 됐는데 답이 안 가는 경우.
  point.decide = function (body) {
    const key = body ? body.kind + (body.trials ? body.trials.q : '') : '?';
    tries[key] = (tries[key] || 0) + 1;
    return ['http500', 'busy', 'html', 'lost', 'ok'][Math.min(tries[key], 5) - 1];
  };
  const { context, page } = await open(site, '?auto=wsls&speed=0&n=30&reset=1');
  await page.waitForSelector('#screen-result:not([hidden])', { timeout: 60000 });
  await waitSynced(page);
  const st = await state(page);
  const sy = await syncState(page);
  // (답이 안 온 경우는 브라우저가 스스로 한 번 더 보내기도 해서, 실패로 세어지는 횟수는 15~20번이다)
  check(S, '실패해도 다시 보내서 5건을 모두 올린다', sy.sent === 5 && sy.pending === 0 && sy.dropped === 0 && sy.failed >= 15, JSON.stringify(sy));
  check(S, '네 가지 고장을 모두 겪었다', ['http500', 'busy', 'html', 'lost', 'ok'].every(function (m) { return point.posts(m).length >= 5; }),
    ['http500', 'busy', 'html', 'lost', 'ok'].map(function (m) { return m + ':' + point.posts(m).length; }).join(' '));
  const numbers = book.records('trials').map(function (r) { return Number(r.trial); }).sort(function (a, b) { return a - b; });
  check(S, '같은 것이 두 번 가도 판 기록은 한 번씩만 들어간다',
    numbers.length === 120 && numbers.every(function (n, i) { return n === i + 1; }) && sheetMatches(book, st), numbers.length);
  const uploads = book.records('uploads');
  const total = function (key) { return uploads.reduce(function (a, u) { return a + Number(u[key] || 0); }, 0); };
  check(S, '두 번째로 온 판 기록은 중복으로 걸러진다', total('added') === 120 && total('duplicate') >= 120, total('added') + ' ' + total('duplicate'));
  const row = book.records('sessions')[0] || {};
  check(S, '세션 기록은 한 줄이고 끝난 상태다', book.records('sessions').length === 1 && same(row.completed, 1) && row.code === st.session.code, JSON.stringify(row));
  check(S, '미리 묻는 요청이 없다', point.problems.length === 0, point.problems.join(' / '));
  record('sync-flaky', st, st.session.code);
  keep('sync-flaky', book);
  noErrors(S, page, true);
  await context.close();
  site.close();
}

async function syncDecline(env) {
  const S = '올리기: 기록 빼기';
  const site = await syncSite(env);
  const point = site.point;
  const book = site.book;
  const of = function (name, pid) { return book.records(name).filter(function (r) { return r.pid === pid; }); };

  // 첫 사람: 기록을 써도 좋다고 함
  let opened = await open(site, '?auto=1&speed=0&n=30&reset=1');
  await opened.page.waitForSelector('#screen-result:not([hidden])', { timeout: 60000 });
  await waitSynced(opened.page);
  const first = await state(opened.page);
  record('sync-keep', first, first.session.code);
  noErrors(S, opened.page);
  await opened.context.close();

  // 둘째 사람: 다 올라간 뒤에 기록을 빼 달라고 함
  opened = await open(site, '?auto=alt&speed=0&n=30&decline=1&reset=1');
  await opened.page.waitForSelector('#screen-result:not([hidden])', { timeout: 60000 });
  await waitSynced(opened.page);
  let st = await state(opened.page);
  const second = st.session.pid;
  let mine = of('uploads', second);
  check(S, '빼 달라고 하면 올라간 판 기록을 지워 달라고 한다',
    mine.map(function (u) { return u.kind + u.q; }).join(' ') === 'quarter1 quarter2 quarter3 quarter4 withdraw' &&
    String(mine[4].note).indexOf('120줄') >= 0, mine.map(function (u) { return u.kind + u.q; }).join(' '));
  check(S, '시트에서 그 사람의 판 기록이 없어진다', of('trials', second).length === 0 && book.records('trials').length === 120);
  check(S, '다른 사람의 판 기록은 그대로 있다', sheetMatches(book, first));
  let row = of('sessions', second)[0] || {};
  check(S, '세션 기록에는 끝까지 했고 빼 달라고 했다는 것만 남는다',
    of('sessions', second).length === 1 && same(row.reconsent, 0) && same(row.completed, 1) && row.code === st.session.code &&
    row.code.length === 21 && row.q_how === '' && row.q_changed === '' && row.q_read === '' && row.ua === '' && row.platform === '' &&
    row.screen_w === '' && row.goals_q1 === '' && row.inapp === '', JSON.stringify(row));
  let left = await opened.page.evaluate(function () {
    const keys = [];
    for (let i = 0; i < localStorage.length; i++) keys.push(localStorage.key(i));
    return keys.sort().join(' ');
  });
  check(S, '이 기기에도 판 기록과 못 보낸 목록이 남지 않는다', left === 'pk1dev.session', left);
  runs.push({ name: 'sync-decline', pid: second, n: 30, startQ: 1, dev: 1, rows: [], code: st.session.code, session: st.session, declined: true });
  noErrors(S, opened.page);
  await opened.context.close();

  // 셋째 사람: 저장 주소가 죽어 있는 동안 끝내고 빼 달라고 함
  point.mode = 'down';
  opened = await open(site, '?auto=llrr&speed=0&n=30&decline=1&reset=1');
  await opened.page.waitForSelector('#screen-result:not([hidden])', { timeout: 60000 });
  await waitGaveUp(opened.page, point);
  st = await state(opened.page);
  const third = st.session.pid;
  const boxed = await opened.page.evaluate(function () { return JSON.parse(localStorage.getItem('pk1dev.outbox')); });
  check(S, '못 보낸 판 기록은 이 기기에서 버리고, 지워 달라는 요청만 남긴다',
    boxed.length === 1 && boxed[0].kind === 'withdraw' && boxed[0].trials === undefined && JSON.stringify(boxed).length < 400 &&
    JSON.stringify(boxed).indexOf('Mozilla') < 0, JSON.stringify(boxed).slice(0, 200));
  point.mode = 'ok';
  await goOnline(opened.page);
  await waitSynced(opened.page);
  row = of('sessions', third)[0] || {};
  check(S, '연결이 돌아오면 빼 달라는 표시가 올라간다',
    of('trials', third).length === 0 && same(row.reconsent, 0) && same(row.completed, 1) && row.code.length === 21 && row.ua === '',
    JSON.stringify(row));
  check(S, '판 기록은 첫 사람 것만 남아 있다', book.records('trials').length === 120 && sheetMatches(book, first) && book.records('sessions').length === 3);
  runs.push({ name: 'sync-decline', pid: third, n: 30, startQ: 1, dev: 1, rows: [], code: st.session.code, session: st.session, declined: true });
  keep('sync-decline', book);
  noErrors(S, opened.page, true);
  await opened.context.close();
  site.close();
}

async function syncResume(env) {
  const S = '올리기: 이어 하기';
  const site = await syncSite(env);
  const point = site.point;
  const book = site.book;
  const { context, page } = await open(site, '?dev=1&n=4&reset=1');
  const again = async function () {
    await open(site, '?dev=1&n=4', { context: context, page: page });
    page._box = null;
    await press(page, '#btn-resume');
  };
  await page.tap('#btn-consent');
  await practice(page);
  await press(page, '#btn-start');
  await playQuarter(page, [0, 1, 1, 0]);
  await page.waitForSelector('#screen-rest:not([hidden])');
  await waitUploads(page, book, 1);
  check(S, '1쿼터가 끝나면 쉬는 화면에서 바로 올린다', book.records('uploads').length === 1 && book.records('trials').length === 4, book.records('uploads').length);
  let row = book.records('sessions')[0] || {};
  check(S, '진행 중의 세션 기록: 아직 끝나지 않음, 재동의는 빈칸',
    same(row.completed, 0) && row.reconsent === '' && row.code === '' && row.q_how === '' && row.goals_q1 !== '' && row.goals_q2 === '' &&
    row.ended_at === '', JSON.stringify(row));

  // 쉬는 화면에서 새로고침
  await again();
  await page.waitForSelector('#screen-rest:not([hidden])');
  await page.waitForTimeout(300);
  check(S, '쉬는 화면에서 새로고침해도 같은 쿼터를 또 올리지 않는다', book.records('uploads').length === 1 && (await syncState(page)).pending === 0);

  // 2쿼터 마지막 판을 차자마자(올리기 전에) 새로고침
  await press(page, '#btn-continue');
  await playQuarter(page, [1, 1, 0]);
  await kick(page, 0);
  let st = await state(page);
  check(S, '마지막 판을 찬 직후에는 아직 올리지 않았다', st.rows.length === 8 && st.screen === 'play' && !st.session.up.q2, JSON.stringify(st.session.up));
  await again();
  await page.waitForSelector('#screen-rest:not([hidden])');
  await waitUploads(page, book, 2);
  check(S, '그때 끊겨도 다시 열면 그 쿼터를 올린다', book.records('uploads').length === 2 && book.records('trials').length === 8, book.records('trials').length);

  // 3쿼터: 저장 주소가 죽어 있음
  point.mode = 'down';
  await press(page, '#btn-continue');
  await playQuarter(page, [0, 0, 1, 0]);
  await page.waitForSelector('#screen-rest:not([hidden])');
  await page.waitForFunction(function () { return window.__pk().sync.failed >= 1; });
  let sy = await syncState(page);
  check(S, '올리지 못해도 게임은 그대로 진행된다', sy.pending === 1 && book.records('trials').length === 8 && await visibleScreens(page) === 'rest', JSON.stringify(sy));
  await again();
  await page.waitForSelector('#screen-rest:not([hidden])');
  await page.waitForFunction(function () { return window.__pk().sync.failed >= 1; });
  sy = await syncState(page);
  check(S, '새로고침해도 못 보낸 것이 그대로 남아 있다(늘어나지 않음)', sy.pending === 1, JSON.stringify(sy));
  await press(page, '#btn-continue');
  await playQuarter(page, [1, 0]);
  point.mode = 'ok';
  await goOnline(page);
  await waitSynced(page);
  check(S, '연결이 돌아오면 경기 도중에도 밀린 쿼터가 올라간다', book.records('trials').length === 12 && (await state(page)).rows.length === 14, book.records('trials').length);
  await playQuarter(page, [1, 1]);
  await page.waitForSelector('#screen-rest:not([hidden])');
  await press(page, '#btn-continue');
  await answerQuestions(page, 0);
  await press(page, '#btn-agree');
  await page.waitForSelector('#screen-result:not([hidden])');
  await waitSynced(page);
  st = await state(page);
  const uploads = book.records('uploads');
  check(S, '끝까지 가면 쿼터 넷과 마지막 세션 기록이 모두 올라가 있다',
    uploads.filter(function (u) { return same(u.added, 4); }).map(function (u) { return u.q; }).join('') === '1234' &&
    uploads[uploads.length - 1].kind === 'finish' && sheetMatches(book, st), uploads.map(function (u) { return u.kind + u.q; }).join(' '));
  row = book.records('sessions')[0] || {};
  check(S, '세션 기록: 이어 한 횟수, 답변, 화면 이탈',
    book.records('sessions').length === 1 && same(row.resumed, 3) && same(row.completed, 1) && same(row.reconsent, 1) &&
    row.q_how.indexOf('번갈아') === 0 && row.q_changed === '예' && row.q_changed_detail.indexOf('2쿼터') === 0 && same(row.q_read, 5) &&
    row.code === st.session.code && same(row.n_away, st.session.nAway), JSON.stringify(row));
  check(S, '미리 묻는 요청이 없다', point.problems.length === 0, point.problems.join(' / '));
  record('sync-resume', st, st.session.code);
  keep('sync-resume', book);
  noErrors(S, page, true);
  await context.close();
  site.close();
}

async function syncOther(env) {
  // 예전 방식(XMLHttpRequest)으로 보내는 브라우저
  let S = '올리기: 예전 브라우저';
  let site = await syncSite(env);
  let point = site.point;
  let opened = await open(site, '?auto=1&speed=0&n=8&reset=1', {
    init: function () { window.fetch = undefined; }
  });
  await opened.page.waitForSelector('#screen-result:not([hidden])', { timeout: 60000 });
  await waitSynced(opened.page);
  let st = await state(opened.page);
  check(S, 'fetch가 없는 브라우저에서도 모두 올라간다',
    await opened.page.evaluate(function () { return typeof window.fetch; }) === 'undefined' &&
    (await syncState(opened.page)).sent === 5 && sheetMatches(site.book, st) && point.problems.length === 0, point.problems.join(' / '));
  record('sync-xhr', st, st.session.code);
  keep('sync-xhr', site.book);
  noErrors(S, opened.page);
  await opened.context.close();
  site.close();

  // 화면을 떠날 때 한 번 더 던져 보기
  S = '올리기: 화면을 떠날 때';
  site = await syncSite(env);
  point = site.point;
  point.mode = 'down';
  opened = await open(site, '?auto=1&speed=0&n=8&reset=1');
  const page = opened.page;
  await page.waitForSelector('#screen-result:not([hidden])', { timeout: 60000 });
  await waitGaveUp(page, point);
  st = await state(page);
  point.mode = 'ok';
  await setHidden(page, true);
  await waitUploads(page, site.book, 5);
  let sy = await syncState(page);
  check(S, '화면을 떠날 때 못 보낸 것을 한 번 더 던진다', sy.beacons === 5 && site.book.records('uploads').length === 5 && sheetMatches(site.book, st), JSON.stringify(sy));
  let row = site.book.records('sessions')[0] || {};
  check(S, '한꺼번에 가도 세션 기록은 끝난 상태로 남는다', same(row.completed, 1) && row.code === st.session.code && same(row.seq, 5), JSON.stringify(row));
  check(S, '답을 받지 못했으니 목록에는 그대로 둔다', sy.pending === 5);
  await setHidden(page, false);
  await waitSynced(page);
  sy = await syncState(page);
  check(S, '돌아오면 다시 보내서 확인하고 목록을 비운다(중복은 걸러짐)',
    sy.sent === 5 && sy.pending === 0 && site.book.records('trials').length === 32 && site.book.records('sessions').length === 1, JSON.stringify(sy));
  await setHidden(page, true);
  await page.waitForTimeout(200);
  check(S, '남은 것이 없으면 떠날 때 아무것도 보내지 않는다', (await syncState(page)).beacons === 5 && site.book.records('uploads').length === 10,
    site.book.records('uploads').length);
  check(S, '미리 묻는 요청이 없다', point.problems.length === 0, point.problems.join(' / '));
  record('sync-beacon', st, st.session.code);
  keep('sync-beacon', site.book);
  noErrors(S, page, true);
  await opened.context.close();
  site.close();

  // 저장 주소가 비어 있을 때
  S = '올리기: 주소 없음';
  opened = await open(env, '?auto=1&speed=0&n=4&reset=1');
  await opened.page.waitForSelector('#screen-result:not([hidden])', { timeout: 60000 });
  st = await state(opened.page);
  sy = await syncState(opened.page);
  check(S, '저장 주소가 비어 있으면 아무것도 보내지도 쌓지도 않는다',
    !sy.on && sy.pending === 0 && st.session.up === undefined &&
    await opened.page.evaluate(function () { return localStorage.getItem('pk1dev.outbox'); }) === null, JSON.stringify(sy));
  check(S, '개발용 결과 화면에 주소가 없다고 보인다', (await opened.page.textContent('#dev-sync')).indexOf('저장 주소 없음') === 0);
  noErrors(S, opened.page);
  await opened.context.close();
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
        noScroll: document.documentElement.scrollHeight <= window.innerHeight && document.documentElement.scrollWidth <= window.innerWidth,
        tip: [rect('practice-tip').top, rect('practice-tip').bottom, ball.bottom, app.bottom].map(Math.round),
        arrows: rect('arrow-left').left >= app.left && rect('arrow-right').right <= app.right
      };
    });
    check(S, tag + ': 골대·골키퍼·공이 화면 안에 겹치지 않게 놓인다',
      layout.goalInside && layout.ballInside && layout.keeperInGoal && layout.noScroll, JSON.stringify(layout));
    check(S, tag + ': 연습 안내 글이 공 아래에, 화면 안에 다 보인다',
      layout.tip[1] - layout.tip[0] > 30 && layout.tip[0] >= layout.tip[2] && layout.tip[1] <= layout.tip[3] && layout.arrows, JSON.stringify(layout.tip));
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
  ['auto', autoFlows], ['plain', plainStart], ['nostorage', noStorage], ['small', smallScreen],
  ['sync', syncNormal], ['sync-outage', syncOutage], ['sync-flaky', syncFlaky], ['sync-decline', syncDecline],
  ['sync-resume', syncResume], ['sync-other', syncOther]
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
  if (outFile) {
    fs.writeFileSync(outFile, JSON.stringify({
      runs: runs, sheets: sheets, timing: timing, checks: results.length, failed: failed, crashed: crashed
    }));
  }
  failed.forEach(function (r) {
    console.log('실패 [' + r.scenario + '] ' + r.name + (r.detail ? ' → ' + r.detail.slice(0, 300) : ''));
  });
  crashed.forEach(function (c) { console.log('중단 ' + c); });
  if (timing.cycleMedian) console.log('차고 나서 다음 판 준비까지: 가운데값 ' + timing.cycleMedian + 'ms, 최대 ' + timing.cycleMax + 'ms');
  if (failed.length || crashed.length) {
    console.log('게임 화면 검사: ' + results.length + '건 중 실패 ' + failed.length + '건, 중단 ' + crashed.length + '건');
    process.exit(1);
  }
  console.log('게임 화면 검사: ' + results.length + '건 모두 통과');
})();
