/* 저장 주소에 시험 기록을 올려 보는 도구. 자동 검사가 아니라, 주소를 새로 받았거나 서버 코드를 다시 배포했을 때 사람이 돌린다.

   node tests/try_endpoint.js <주소> [--n 12] [--decline] [--fast]
   node tests/try_endpoint.js --fake [--decline] [--slow]   가짜 시트로 이 도구 자체를 확인(pytest에서 돈다)

   하는 일
     1) 주소를 로그인하지 않은 브라우저로 열어 "준비됨"이 나오는지 본다.
     2) 게임을 폰 크기 화면에서 개발용 자동 진행으로 끝까지 돌린다(쿼터당 n판). 기록이 그 주소로 올라간다.
     3) 같은 판 기록을 한 번 더 보내서 "이미 있는 줄"이라는 답이 오는지 본다(시트에 실제로 들어가 있다는 확인).
     4) --decline: 끝에서 기록을 빼 달라고 하는 참여자를 한 명 더 돌려, 그 뒤로는 받지 않는다는 답이 오는지 본다.

   올라가는 것은 모두 개발용 기록(dev 칸이 1)이라 분석에서는 기본으로 빠진다.
   --fast 는 기다림 없이 진행한다(실패했을 때 다시 보내기도 쉬지 않고 하므로 실제 주소에는 쓰지 않는 편이 좋다).
   가짜 시트에서는 기다림 없이 진행하고, --slow 를 주면 실제 속도로 진행한다.
   1)에서 "준비됨"이 나오지 않으면 거기서 멈춘다(받지 못할 주소에 기록을 보내지 않는다).
   끝나는 값: 0 = 모두 확인, 1 = 실패 있음, 2 = playwright가 없어 실행하지 못함 */

'use strict';

let playwright;
try {
  playwright = require('playwright');
} catch (e) {
  console.log('playwright가 없어 건너뜁니다');
  process.exit(2);
}
const { chromium, devices } = playwright;
const { serveGame } = require('./site.js');

const REAL = /^https:\/\/script\.google\.com\/macros\/s\/[A-Za-z0-9_-]+\/exec$/;
const SIDES = { shot: 1, keeper: 1, p1: 1, p2: 1, p3: 1 };
const PHONE = devices['iPhone 13'];

const args = process.argv.slice(2);
function flag(name) {
  return args.indexOf(name) >= 0;
}
function valueOf(name, fallback) {
  const at = args.indexOf(name);
  return at >= 0 && args[at + 1] ? args[at + 1] : fallback;
}
const fake = flag('--fake');
const decline = flag('--decline');
const fast = flag('--fast') || (fake && !flag('--slow'));
const perQuarter = Math.max(4, Math.min(150, parseInt(valueOf('--n', '12'), 10) || 12));
const given = args.filter(function (a, i) { return a.indexOf('--') !== 0 && args[i - 1] !== '--n'; })[0] || '';

let failed = 0;
function say(ok, text, detail) {
  if (!ok) failed += 1;
  console.log((ok ? '  통과  ' : '  실패  ') + text + (detail ? '  → ' + detail : ''));
}

function hostOf(address) {
  try {
    return new URL(address).host;
  } catch (e) {
    return '';
  }
}

// 페이지에서, 게임이 보내는 것과 같은 방식으로 글을 보내고 답을 받는다.
function postFromPage(page, address, body) {
  return page.evaluate(async function (input) {
    try {
      const res = await fetch(input.address, {
        method: 'POST', body: input.text, credentials: 'omit', redirect: 'follow',
        headers: { 'Content-Type': 'text/plain;charset=utf-8' }
      });
      const text = await res.text();
      try {
        return { status: res.status, reply: JSON.parse(text) };
      } catch (e) {
        return { status: res.status, text: text.slice(0, 200) };
      }
    } catch (e) {
      return { error: String(e && e.message ? e.message : e) };
    }
  }, { address: address, text: JSON.stringify(body) });
}

function quarterBody(st, q) {
  const cols = Object.keys(st.rows[0]);
  const rows = st.rows.filter(function (r) { return r.q === q; }).map(function (r) {
    return cols.map(function (c) { return SIDES[c] ? 'LR'.charAt(r[c]) : r[c]; });
  });
  return { v: 1, pid: st.session.pid, dev: 1, kind: 'quarter', trials: { q: q, cols: cols, rows: rows } };
}

/* 게임을 자동 진행으로 끝까지 돌리고, 올리기가 끝날 때까지 기다린다.
   돌려주는 것: { st: 화면의 상태, sy: 올리기 상태, net: 저장 주소와 주고받은 것, replies: 서버의 답, errors, page, context } */
async function play(browser, base, address, hosts, withdraw) {
  const context = await browser.newContext({
    userAgent: PHONE.userAgent, viewport: { width: 390, height: 664 }, deviceScaleFactor: 1, isMobile: true, hasTouch: true
  });
  const page = await context.newPage();
  const out = { net: [], replies: [], errors: [], page: page, context: context, st: null, sy: null, timedOut: '' };
  page.on('pageerror', function (e) { out.errors.push('오류: ' + e.message); });
  page.on('console', function (m) { if (m.type() === 'error') out.errors.push('콘솔: ' + m.text().slice(0, 160)); });
  page.on('requestfailed', function (r) {
    if (hosts.indexOf(hostOf(r.url())) >= 0) out.net.push(r.method() + ' 실패(' + (r.failure() ? r.failure().errorText : '?') + ') ' + hostOf(r.url()));
  });
  page.on('response', function (r) {
    if (hosts.indexOf(hostOf(r.url())) < 0) return;
    out.net.push(r.request().method() + ' ' + r.status() + ' ' + hostOf(r.url()));
    if (r.status() !== 200) return;
    r.text().then(function (text) {
      try {
        out.replies.push(JSON.parse(text));
      } catch (e) { /* JSON이 아닌 답 */ }
    }, function () { /* 답을 읽을 수 없는 요청 */ });
  });

  const query = '?auto=1&n=' + perQuarter + '&reset=1' + (fast ? '&speed=0' : '') + (withdraw ? '&decline=1' : '');
  await page.goto(base + '/' + query);
  try {
    await page.waitForSelector('#screen-result:not([hidden])', { timeout: fast ? 90000 : 120000 + perQuarter * 4 * 1500 });
  } catch (e) {
    out.timedOut = '게임이 결과 화면까지 가지 못함';
  }
  if (!out.timedOut) {
    try {
      await page.waitForFunction(function () {
        const s = window.__pk().sync;
        return s.pending === 0 && !s.busy;
      }, null, { timeout: 180000 });
    } catch (e) {
      out.timedOut = '3분 안에 다 올리지 못함';
    }
  }
  out.st = await page.evaluate(function () { return JSON.parse(JSON.stringify(window.__pk())); });
  out.sy = out.st.sync;
  await page.waitForTimeout(200);
  return out;
}

function netSummary(net) {
  const count = {};
  net.forEach(function (line) { count[line] = (count[line] || 0) + 1; });
  return Object.keys(count).map(function (line) { return line + ' ×' + count[line]; }).join(', ');
}

(async function main() {
  let address = given.trim();
  let point = null;
  let server = null;
  if (fake) {
    const sheets = require('./fake_sheets.js');
    server = sheets.loadServer();
    point = await sheets.startEndpoint(server);
    address = point.address;
  } else if (!REAL.test(address)) {
    console.log('주소가 웹 앱 주소 모양이 아닙니다: ' + (address || '(없음)'));
    console.log('https://script.google.com/macros/s/…/exec 모양이어야 합니다(끝이 /dev 인 주소는 만든 사람만 열 수 있는 시험용 주소입니다).');
    process.exit(1);
  }
  const hosts = fake ? point.origins.map(hostOf) : ['script.google.com', 'script.googleusercontent.com'];
  console.log('저장 주소: ' + (fake ? '가짜 시트(' + address + ')' : address));
  console.log('쿼터당 ' + perQuarter + '판, ' + (fast ? '기다림 없이' : '실제 속도로') + ' 진행');

  const browser = await chromium.launch();
  const site = await serveGame(address);
  const base = 'http://127.0.0.1:' + site.address().port;
  const seen = [];

  // 2)~4): 1)에서 주소가 준비된 것을 본 뒤에만 한다
  async function uploads() {
    // ----- 2) 게임을 끝까지 돌려 올리기 -----
    console.log('\n2) 게임을 자동으로 끝까지 진행하며 올리기');
    const started = Date.now();
    const run = await play(browser, base, address, hosts, false);
    const st = run.st;
    const sy = run.sy;
    const total = perQuarter * 4;
    console.log('  참여자 ' + st.session.pid + ', ' + ((Date.now() - started) / 1000).toFixed(1) + '초');
    say(!run.timedOut, '끝까지 진행하고 다 올렸다', run.timedOut);
    say(st.rows.length === total && st.session.stage === 'done', '판 기록 ' + total + '줄이 만들어졌다', st.rows.length + '줄');
    say(sy.on && sy.sent === 5 && sy.pending === 0 && sy.dropped === 0,
      '5건(쿼터 4번 + 마지막 세션 기록)을 모두 보냈고 남은 것이 없다', JSON.stringify(sy));
    if (sy.failed) console.log('  참고  실패했다가 다시 보낸 것이 ' + sy.failed + '번 있다(마지막 까닭: ' + sy.error + ')');
    const added = run.replies.reduce(function (sum, r) { return sum + (r && r.added ? r.added : 0); }, 0);
    if (run.replies.length) {
      say(added === total && run.replies.every(function (r) { return r && r.ok === true; }),
        '서버가 판 기록 ' + total + '줄을 더했다고 답했다', '더한 줄 ' + added + ', 답 ' + run.replies.length + '건');
    } else {
      console.log('  참고  서버의 답을 따로 읽지 못했다(아래 3번으로 확인한다)');
    }
    say(run.errors.length === 0, '브라우저 오류가 없다', run.errors.slice(0, 3).join(' / '));
    console.log('  주고받은 것: ' + (netSummary(run.net) || '(없음)'));
    seen.push({ pid: st.session.pid, rows: total, declined: false });

    // ----- 3) 다시 보내 확인 -----
    console.log('\n3) 같은 판 기록을 다시 보내 보기(시트에 들어가 있으면 "이미 있음"이라고 답한다)');
    for (let q = 1; q <= 4; q++) {
      const back = await postFromPage(run.page, address, quarterBody(st, q));
      const r = back.reply || {};
      say(r.ok === true && r.added === 0 && r.duplicate === perQuarter,
        q + '쿼터: 이미 있는 줄 ' + perQuarter + '개, 새로 더한 줄 0개', JSON.stringify(back));
    }
    await run.context.close();

    // ----- 4) 기록 빼기 -----
    if (decline) {
      console.log('\n4) 끝에서 "내 기록은 빼 주세요"를 고르는 참여자');
      const gone = await play(browser, base, address, hosts, true);
      const pid = gone.st.session.pid;
      console.log('  참여자 ' + pid);
      say(!gone.timedOut, '끝까지 진행하고 다 올렸다', gone.timedOut);
      say(gone.st.session.reconsent === 0 && String(gone.st.session.code).length === 24, '판 기록이 없는 24글자 코드(총 골 수만 든 것)가 나왔다', gone.st.session.code);
      say(gone.sy.pending === 0 && gone.sy.dropped === 0 && gone.sy.sent >= 1, '지워 달라는 요청까지 모두 보냈다', JSON.stringify(gone.sy));
      const removed = gone.replies.filter(function (r) { return r && r.removed !== undefined; })[0];
      if (removed) console.log('  서버의 답: 지운 판 기록 ' + removed.removed + '줄');
      const back = await postFromPage(gone.page, address, { v: 1, pid: pid, dev: 1, kind: 'finish' });
      say(!!back.reply && back.reply.ok === true && back.reply.withdrawn === true,
        '그 뒤에 이 참여자의 기록을 보내면 받지 않는다', JSON.stringify(back));
      say(gone.errors.length === 0, '브라우저 오류가 없다', gone.errors.slice(0, 3).join(' / '));
      console.log('  주고받은 것: ' + (netSummary(gone.net) || '(없음)'));
      await gone.context.close();
      seen.push({ pid: pid, rows: 0, declined: true });
    }

    // ----- 가짜 시트일 때: 시트를 직접 들여다본다 -----
    if (fake) {
      console.log('\n가짜 시트의 내용');
      const trials = server.book.records('trials');
      const sessions = server.book.records('sessions');
      seen.forEach(function (one) {
        const mine = trials.filter(function (r) { return r.pid === one.pid; }).length;
        const row = sessions.filter(function (r) { return r.pid === one.pid; })[0] || {};
        say(mine === one.rows && String(row.completed) === '1' && String(row.reconsent) === (one.declined ? '0' : '1'),
          one.pid + ': 판 기록 ' + one.rows + '줄, 세션 기록 한 줄(재동의 ' + (one.declined ? 0 : 1) + ')',
          mine + '줄, ' + JSON.stringify({ completed: row.completed, reconsent: row.reconsent }));
      });
      say(point.problems.length === 0 && server.book.problems.length === 0, '요청과 시트에 문제가 없다',
        point.problems.concat(server.book.problems).join(' / '));
    }
  }

  try {
    // ----- 1) 주소 열어 보기 -----
    console.log('\n1) 주소를 로그인하지 않은 브라우저로 열어 보기');
    const context = await browser.newContext();
    const page = await context.newPage();
    let text = '';
    let landed = '';
    try {
      await page.goto(address, { waitUntil: 'domcontentloaded', timeout: 45000 });
      text = (await page.evaluate(function () { return document.body ? document.body.innerText : ''; })).trim();
      landed = hostOf(page.url());
    } catch (e) {
      text = '열지 못함: ' + String(e.message).split('\n')[0];
    }
    await context.close();
    let hint = text.slice(0, 120);
    if (landed.indexOf('accounts.google.com') >= 0) hint = '로그인 화면이 나옴(배포의 "액세스 권한이 있는 사용자"가 "모든 사용자"가 아님)';
    else if (text.indexOf('스프레드시트를 찾지 못') >= 0) hint = '코드가 스프레드시트와 묶이지 않은 곳에 있음';
    else if (text.indexOf('doGet') >= 0) hint = '코드가 덜 붙었거나 저장되지 않음: ' + text.slice(0, 80);
    const ready = text.indexOf('준비됨') >= 0;
    say(ready, '"준비됨"이 보인다', ready ? text : hint);
    if (ready) await uploads();
    else console.log('\n주소가 준비되지 않아 여기서 멈춥니다(기록은 보내지 않았습니다).');
  } finally {
    await browser.close();
    site.close();
    if (point) point.close();
  }

  if (seen.length) console.log('\n시트에서 볼 것');
  seen.forEach(function (one) {
    if (one.declined) {
      console.log('  - sessions 탭: ' + one.pid + ' 한 줄(completed 1, reconsent 0, 24글자 코드). trials 탭에는 이 참여자의 줄이 없다.');
    } else {
      console.log('  - trials 탭: pid가 ' + one.pid + '인 줄 ' + one.rows + '개(dev 칸은 1)');
      console.log('  - sessions 탭: ' + one.pid + ' 한 줄(completed 1, reconsent 1, 결과 코드)');
    }
  });
  if (seen.length) console.log('  - uploads 탭: 받은 요청이 한 줄씩(위에서 다시 보낸 것은 added 0)');
  console.log('\n' + (failed ? '실패 ' + failed + '건' : '모두 확인됨'));
  process.exit(failed ? 1 : 0);
})().catch(function (e) {
  console.log('도구가 중단됨: ' + (e && e.stack ? e.stack : e));
  process.exit(1);
});
