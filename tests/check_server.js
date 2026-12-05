/* 기록을 받아 적는 서버 코드(apps_script/Code.gs)를 가짜 시트 위에서 돌려 보는 검사.

   node tests/check_server.js

   - 판 기록 덧붙이기와 중복 거르기, 세션 기록 고쳐 쓰기, 기록 빼기(지우기), 형식이 틀린 요청 거절,
     수식으로 읽힐 글 막기, 줄·열이 모자랄 때 늘리기를 확인한다.
   - '일반 텍스트' 칸의 숫자가 글자로 남는 경우와 숫자로 남는 경우 양쪽으로 돌린다.
   끝나는 값: 0 = 모두 통과, 1 = 실패 있음 */

'use strict';

const path = require('path');
const Core = require(path.join(__dirname, '..', 'docs', 'js', 'core.js'));
const { loadServer } = require('./fake_sheets.js');

const results = [];
let tag = '';

function check(name, ok, detail) {
  results.push({ name: tag + name, ok: !!ok, detail: detail === undefined ? '' : String(detail) });
}

const COLS = ['q', 't', 'trial', 'shot', 'keeper', 'goal', 'p1', 'p1_hit', 'p1_lvl', 'p2', 'p2_hit', 'p2_lvl',
  'p3', 'p3_hit', 'p3_lvl', 'gk_mode', 'gk_plan', 'gk_lvl', 'decided_ms', 'shown_ms', 'touch_ms', 'rt_ms', 'away'];
const SIDES = { shot: 1, keeper: 1, p1: 1, p2: 1, p3: 1 };

// 게임 규칙 코드로 한 사람의 판 기록을 만들어, 서버에 보내는 모양으로 바꾼다.
function play(pid, n) {
  const shots = [];
  const rng = new Core.Mulberry32(Core.fnv1a32(pid + 'x'));
  for (let i = 0; i < 4 * n; i++) shots.push(rng.bit());
  const rows = Core.replay(Core.fnv1a32(pid), shots, { nPerQuarter: n }).rows;
  rows.forEach(function (row, i) {
    row.decided_ms = 1000 * i;
    row.shown_ms = 1000 * i + 16;
    row.touch_ms = 1000 * i + 400;
    row.rt_ms = 384;
    row.away = 0;
  });
  return rows;
}

function lines(rows) {
  return rows.map(function (row) {
    return COLS.map(function (name) { return SIDES[name] ? 'LR'.charAt(row[name]) : row[name]; });
  });
}

function sessionOf(pid, seq, extra) {
  return Object.assign({
    version: '1.0.0', started_at: '2026-12-11T05:00:00.000Z', ended_at: '', completed: 0, reconsent: '',
    q_how: '', q_changed: '', q_changed_detail: '', q_read: '', goals_q1: '', goals_q2: '', goals_q3: '', goals_q4: '',
    n_per_quarter: 6, n_away: 0, resumed: 0, ua: 'Mozilla/5.0 (검사)', platform: 'iPhone', lang: 'ko-KR',
    screen_w: 390, screen_h: 844, dpr: 3, inapp: 'kakaotalk', code: '', storage: 1, replay_mismatch: 0, seq: seq
  }, extra || {});
}

function quarter(pid, rows, q, n, seq, extra) {
  return {
    v: 1, pid: pid, dev: 0, kind: 'quarter',
    trials: { q: q, cols: COLS, rows: lines(rows.slice((q - 1) * n, q * n)) },
    session: sessionOf(pid, seq, extra)
  };
}

function finish(pid, seq, extra) {
  return {
    v: 1, pid: pid, dev: 0, kind: 'finish',
    session: sessionOf(pid, seq, Object.assign({
      ended_at: '2026-12-11T05:15:00.000Z', completed: 1, reconsent: 1, q_how: '번갈아 찼어요', q_changed: '예',
      q_changed_detail: '2쿼터부터', q_read: 5, goals_q1: 3, goals_q2: 2, goals_q3: 4, goals_q4: 4, code: 'CODE' + pid
    }, extra || {}))
  };
}

function withdraw(pid) {
  return {
    v: 1, pid: pid, dev: 0, kind: 'withdraw',
    session: { version: '1.0.0', started_at: '2026-12-11T05:00:00.000Z', ended_at: '2026-12-11T05:15:00.000Z', n_per_quarter: 6, code: 'SHORT' + pid }
  };
}

function of(records, pid) {
  return records.filter(function (r) { return String(r.pid) === pid; });
}

function same(a, b) {
  return String(a) === String(b);
}

const A = 'KQ7M2XPA';
const B = 'ZB3RT9CD';
const C = 'HW5NY2EF';

function runAll(options) {
  const N = 6;
  const rowsA = play(A, N);
  const rowsB = play(B, N);
  const rowsC = play(C, N);
  let s = loadServer(options);
  let reply;

  // ----- 처음 받기 -----
  check('주소를 열면 준비됐다는 글이 나온다', s.get().indexOf('준비됨') >= 0, s.get());
  reply = s.send(quarter(A, rowsA, 1, N, 1));
  check('첫 쿼터를 받으면 6줄이 더해진다', reply.ok === true && reply.added === N && reply.duplicate === 0, JSON.stringify(reply));
  check('시트 세 장이 생긴다', ['sessions', 'trials', 'uploads'].every(function (n) { return s.book.sheet(n); }),
    s.book.sheets.map(function (x) { return x.name; }).join(' '));
  const trials = s.book.sheet('trials');
  const sessions = s.book.sheet('sessions');
  check('열 이름 줄이 맞고 고정되어 있다',
    trials.cells[0].slice(0, 5).join(',') === 'pid,dev,q,t,trial' && trials.getLastColumn() === 26 &&
    sessions.getLastColumn() === 30 && trials.getFrozenRows() === 1 && sessions.cells[0].indexOf('seq') === 28,
    trials.getLastColumn() + ' ' + sessions.getLastColumn());
  check('열이 모자라면 늘린다(세션 기록은 30칸)', sessions.getMaxColumns() >= 30, sessions.getMaxColumns());
  let got = s.book.records('trials');
  check('판 기록의 값이 보낸 것과 같다', got.length === N && got.every(function (r, i) {
    const row = rowsA[i];
    return r.pid === A && same(r.dev, 0) && same(r.q, 1) && same(r.t, row.t) && same(r.trial, row.trial) &&
      r.shot === 'LR'.charAt(row.shot) && r.keeper === 'LR'.charAt(row.keeper) && same(r.goal, row.goal) &&
      r.p3 === 'LR'.charAt(row.p3) && r.p3_lvl === row.p3_lvl && r.gk_mode === row.gk_mode && r.gk_plan === row.gk_plan &&
      r.gk_lvl === row.gk_lvl && same(r.rt_ms, 384) && same(r.away, 0) && /^2\d{3}-/.test(String(r.received_at));
  }), JSON.stringify(got[0]));
  got = s.book.records('sessions');
  check('세션 기록이 한 줄 생긴다', got.length === 1 && got[0].pid === A && same(got[0].completed, 0) && got[0].reconsent === '' &&
    got[0].ua === 'Mozilla/5.0 (검사)' && same(got[0].seq, 1) && same(got[0].n_per_quarter, 6), JSON.stringify(got[0]));
  check('받은 요청이 기록된다', s.book.records('uploads').length === 1 && s.book.records('uploads')[0].kind === 'quarter' &&
    same(s.book.records('uploads')[0].added, N));

  // ----- 중복 거르기 -----
  reply = s.send(quarter(A, rowsA, 1, N, 1));
  check('같은 것을 다시 보내면 더해지지 않는다', reply.ok && reply.added === 0 && reply.duplicate === N && s.book.records('trials').length === N,
    JSON.stringify(reply));
  const mixed = quarter(A, rowsA, 1, N, 2);
  mixed.trials.rows = lines(rowsA.slice(3, 9));
  reply = s.send(mixed);
  check('일부만 겹치면 새 판만 더해진다', reply.added === 3 && reply.duplicate === 3 && s.book.records('trials').length === 9, JSON.stringify(reply));
  reply = s.send(quarter(B, rowsB, 1, N, 1));
  check('다른 사람의 같은 판 번호는 따로 받는다', reply.added === N && of(s.book.records('trials'), B).length === N);

  // ----- 세션 기록 고쳐 쓰기 -----
  s.send(quarter(A, rowsA, 2, N, 3, { goals_q1: 3, goals_q2: 2 }));
  got = of(s.book.records('sessions'), A);
  check('새 세션 기록이 오면 그 줄을 고쳐 쓴다', got.length === 1 && same(got[0].seq, 3) && same(got[0].goals_q2, 2), JSON.stringify(got));
  s.send(quarter(A, rowsA, 2, N, 2, { goals_q1: 9 }));
  got = of(s.book.records('sessions'), A);
  check('더 오래된 세션 기록이 늦게 와도 덮어쓰지 않는다', same(got[0].seq, 3) && same(got[0].goals_q1, 3), JSON.stringify(got[0]));
  s.send(finish(A, 6));
  s.send(quarter(A, rowsA, 3, N, 4));
  s.send(quarter(A, rowsA, 4, N, 5));
  got = of(s.book.records('sessions'), A);
  check('끝난 기록이 먼저 오고 쿼터 기록이 나중에 와도 끝난 기록이 남는다',
    got.length === 1 && same(got[0].completed, 1) && same(got[0].reconsent, 1) && got[0].q_how === '번갈아 찼어요' &&
    same(got[0].q_read, 5) && got[0].code === 'CODE' + A && of(s.book.records('trials'), A).length === 4 * N, JSON.stringify(got[0]));
  check('세션 기록은 사람마다 한 줄', s.book.records('sessions').length === 2);

  // ----- 기록 빼기 -----
  s.send(quarter(C, rowsC, 1, N, 1));
  s.send(quarter(B, rowsB, 2, N, 2));
  s.send(quarter(C, rowsC, 2, N, 2));
  s.send(quarter(B, rowsB, 3, N, 3));     // B의 줄이 A, C의 줄 사이사이에 흩어져 있다
  const before = s.book.records('trials').length;
  reply = s.send(withdraw(B));
  got = s.book.records('trials');
  check('빼 달라고 하면 그 사람의 판 기록만 모두 지운다',
    reply.ok && reply.removed === 3 * N && of(got, B).length === 0 && got.length === before - 3 * N &&
    of(got, A).length === 4 * N && of(got, C).length === 2 * N, JSON.stringify(reply));
  check('남은 사람들의 판 기록은 순서와 값이 그대로다',
    of(got, A).map(function (r) { return Number(r.trial); }).join() === rowsA.map(function (r) { return r.trial; }).join() &&
    of(got, C).every(function (r, i) { return r.shot === 'LR'.charAt(rowsC[i].shot); }));
  got = of(s.book.records('sessions'), B);
  check('뺀 사람의 세션 기록에는 끝까지 했고 빼 달라고 했다는 것만 남는다',
    got.length === 1 && same(got[0].reconsent, 0) && same(got[0].completed, 1) && got[0].code === 'SHORT' + B &&
    got[0].ua === '' && got[0].q_how === '' && got[0].platform === '' && got[0].screen_w === '' && got[0].goals_q1 === '' &&
    same(got[0].n_per_quarter, 6), JSON.stringify(got[0]));
  reply = s.send(quarter(B, rowsB, 4, N, 4));
  check('뺀 사람의 기록이 늦게 도착해도 받지 않는다', reply.ok && reply.withdrawn === true && of(s.book.records('trials'), B).length === 0,
    JSON.stringify(reply));
  reply = s.send(finish(B, 9));
  got = of(s.book.records('sessions'), B);
  check('뺀 사람의 세션 기록이 늦게 도착해도 받지 않는다', reply.withdrawn === true && same(got[0].reconsent, 0) && got[0].q_how === '', JSON.stringify(got[0]));
  reply = s.send(withdraw(B));
  check('빼 달라는 요청을 두 번 받아도 괜찮다', reply.ok && reply.removed === 0 && of(s.book.records('sessions'), B).length === 1);
  const uploads = s.book.records('uploads');
  check('지운 줄 수가 요청 기록에 남는다', uploads.some(function (u) { return u.kind === 'withdraw' && String(u.note).indexOf('18줄') >= 0; }));

  s = loadServer(options);
  reply = s.send(withdraw(C));
  check('올라온 것이 없는 사람이 빼 달라고 해도 표시가 남는다',
    reply.ok && reply.removed === 0 && same(s.book.records('sessions')[0].reconsent, 0) && s.book.records('sessions')[0].pid === C);
  reply = s.send(quarter(C, rowsC, 1, N, 1));
  check('그 뒤에 온 기록은 받지 않는다', reply.withdrawn === true && s.book.records('trials').length === 0);

  // 시트에 빈 줄이 하나도 없을 때(열 이름 줄 + 그 사람의 줄뿐)도 지울 수 있다
  s = loadServer(Object.assign({ gridRows: 2 }, options));
  s.sandbox.GROW_ROWS = 1;
  s.send(quarter(A, rowsA, 1, N, 1));
  check('줄이 모자라면 늘려서 적는다', s.book.sheet('trials').getMaxRows() === N + 1 && s.book.records('trials').length === N,
    s.book.sheet('trials').getMaxRows());
  reply = s.send(withdraw(A));
  check('빈 줄이 없는 시트에서도 기록을 지울 수 있다', reply.ok && reply.removed === N && s.book.records('trials').length === 0, JSON.stringify(reply));
  reply = s.send(quarter(B, rowsB, 1, N, 1));
  check('지운 뒤에도 이어서 받을 수 있다', reply.added === N && s.book.records('trials').length === N);

  // ----- 많이 쌓였을 때 -----
  s = loadServer(options);
  const long = play(A, 150);
  for (let q = 1; q <= 4; q++) s.send(quarter(A, long, q, 150, q));
  const longB = play(B, 150);
  for (let q = 1; q <= 4; q++) s.send(quarter(B, longB, q, 150, q));
  const big = s.book.sheet('trials');
  got = s.book.records('trials');
  check('1,000줄을 넘어도 받는다(600판 두 사람)', got.length === 1200 && big.getMaxRows() >= 1201 && of(got, B).length === 600, got.length);
  check('늘어난 줄도 일반 텍스트 서식이다', big.allText(1));
  reply = s.send(quarter(B, longB, 3, 150, 9));
  check('많이 쌓인 뒤에도 중복을 거른다', reply.added === 0 && reply.duplicate === 150);
  reply = s.send(withdraw(A));
  check('많이 쌓인 뒤에도 한 사람 것만 지운다', reply.removed === 600 && s.book.records('trials').length === 600 &&
    of(s.book.records('trials'), B).length === 600);
  const tooMany = quarter(A, long, 1, 150, 1);
  tooMany.pid = C;
  tooMany.trials.rows = lines(long.slice(0, 201));
  reply = s.send(tooMany);
  check('한 번에 너무 많은 줄은 받지 않는다', reply.ok === false && reply.drop === true && of(s.book.records('trials'), C).length === 0, JSON.stringify(reply));

  // ----- 형식이 틀린 요청 -----
  s = loadServer(options);
  const bad = function (name, change, text) {
    const body = quarter(A, rowsA, 1, N, 1);
    if (change) change(body);
    const out = s.send(text === undefined ? body : text);
    check('거절: ' + name, out.ok === false && out.drop === true && s.book.records('trials').length === 0 &&
      s.book.records('sessions').length === 0, JSON.stringify(out));
  };
  bad('버전이 다름', function (b) { b.v = 2; });
  bad('참여자 ID가 소문자', function (b) { b.pid = 'kq7m2xpa'; });
  bad('참여자 ID가 짧음', function (b) { b.pid = 'KQ7M2XP'; });
  bad('참여자 ID에 쓰지 않는 글자(O)', function (b) { b.pid = 'KO7M2XPA'; });
  bad('참여자 ID가 숫자로 시작', function (b) { b.pid = '2Q7M2XPA'; });
  bad('참여자 ID가 글자가 아님', function (b) { b.pid = 12345678; });
  bad('종류를 모름', function (b) { b.kind = 'delete'; });
  bad('방향이 L/R이 아님', function (b) { b.trials.rows[2][3] = 'X'; });
  bad('방향이 숫자', function (b) { b.trials.rows[0][4] = 0; });
  bad('숫자 칸에 글자', function (b) { b.trials.rows[1][2] = '7'; });
  bad('숫자 칸에 음수', function (b) { b.trials.rows[1][18] = -5; });
  bad('숫자 칸이 비어 있음', function (b) { b.trials.rows[1][19] = null; });
  bad('낱말 칸에 수식', function (b) { b.trials.rows[0][8] = '=1+1'; });
  bad('낱말 칸이 너무 김', function (b) { b.trials.rows[0][15] = 'ABCDEFGHI'; });
  bad('칸 이름이 없음', function (b) { b.trials.cols = []; });
  bad('칸 이름이 모자람', function (b) { b.trials.cols = COLS.slice(0, 10); });
  bad('줄이 배열이 아님', function (b) { b.trials.rows[0] = null; });
  bad('읽을 수 없는 글', null, '{"v":1,');
  bad('빈 글', null, '');
  bad('배열', null, '[1,2,3]');
  bad('너무 큰 글', null, JSON.stringify({ v: 1, pid: A, kind: 'finish', pad: new Array(210000).join('x') }));
  const rejected = s.book.records('uploads');
  check('거절한 요청도 요청 기록에 남는다', rejected.length === 21 && rejected.every(function (u) { return u.kind === 'rejected' && u.note; }),
    rejected.length);
  const partial = quarter(A, rowsA, 1, N, 1);
  partial.trials.rows[N - 1][3] = 'X';
  s.send(partial);
  check('한 줄이라도 틀리면 그 요청의 줄은 하나도 넣지 않는다', s.book.records('trials').length === 0);
  reply = s.send(quarter(A, rowsA, 1, N, 1));
  check('거절한 뒤에도 제대로 된 요청은 받는다', reply.ok && reply.added === N);

  // ----- 잠깐의 문제: 다시 보내면 되는 것 -----
  s = loadServer(options);
  s.lockBusy = true;
  reply = s.send(quarter(A, rowsA, 1, N, 1));
  check('시트가 바쁘면 다시 보내라는 답을 준다(버리라는 표시 없음)', reply.ok === false && !reply.drop && /Lock/.test(reply.error), JSON.stringify(reply));
  s.lockBusy = false;
  s.book.failNext = 'Service Spreadsheets failed';
  reply = s.send(quarter(A, rowsA, 1, N, 1));
  check('시트 오류에도 다시 보내라는 답을 준다', reply.ok === false && !reply.drop && s.book.sheets.length === 0, JSON.stringify(reply));
  reply = s.send(quarter(A, rowsA, 1, N, 1));
  check('그 뒤에 다시 보내면 받는다', reply.ok && reply.added === N);
  check('답은 JSON 형식이다', s.post(JSON.stringify(quarter(A, rowsA, 1, N, 1))).mime === 'application/json');

  // ----- 스프레드시트에 묶이지 않은 곳에 코드를 붙여 넣은 경우 -----
  s = loadServer(options);
  s.unbound = true;
  check('스프레드시트가 없으면 주소를 열었을 때 준비됐다고 하지 않는다',
    s.get().indexOf('준비됨') < 0 && s.get().indexOf('스프레드시트') >= 0, s.get());
  reply = s.send(quarter(A, rowsA, 1, N, 1));
  check('스프레드시트가 없으면 다시 보내라는 답을 준다(버리라는 표시 없음)',
    reply.ok === false && !reply.drop && reply.error === 'no spreadsheet', JSON.stringify(reply));
  s.unbound = false;
  reply = s.send(quarter(A, rowsA, 1, N, 1));
  check('스프레드시트가 생기면 받는다', reply.ok && reply.added === N && s.get().indexOf('준비됨') >= 0);

  // ----- 수식으로 읽힐 글, 긴 글 -----
  s = loadServer(options);
  const texts = ['=IMPORTXML("x","y")', '+82 10', '-_- 그냥 찼어요', '@누구', "'따옴표로 시작", '줄을\n바꿔 쓴 답', '쉼표, 그리고 "따옴표"'];
  texts.forEach(function (text, i) {
    const pid = 'A' + 'BCDEFGH'.charAt(i) + '234567';
    s.send(finish(pid, 1, { q_how: text, q_changed_detail: text }));
  });
  got = s.book.records('sessions');
  check('수식처럼 생긴 답도 글자 그대로 남는다', got.length === texts.length && got.every(function (r, i) {
    return r.q_how === texts[i] && r.q_changed_detail === texts[i];
  }), JSON.stringify(got.map(function (r) { return r.q_how; })));
  check('수식으로 읽힐 글이 그대로 들어간 칸이 없다', s.book.problems.length === 0, s.book.problems.join(' / '));
  s.send(finish(A, 1, { q_how: new Array(900).join('가'), ua: 'a\u0000b\tc', lang: { x: 1 }, platform: ['p'], screen_w: null }));
  got = of(s.book.records('sessions'), A)[0];
  check('긴 글은 600자에서 자르고 이상한 값은 비운다', got.q_how.length === 600 && got.ua === 'a b c' && got.lang === '' &&
    got.platform === '' && got.screen_w === '', got.q_how.length + ' ' + JSON.stringify(got.ua));
  const csv = s.book.csv('sessions');
  check('CSV로 내려받은 모양: 열 이름 줄과 따옴표 처리', csv.indexOf('pid,dev,version,started_at') === 0 &&
    csv.indexOf('"쉼표, 그리고 ""따옴표"""') > 0 && csv.indexOf('"줄을\n바꿔 쓴 답"') > 0);

  // ----- 예전 코드로 만든 시트에 새 열이 생기는 경우 -----
  s = loadServer(options);
  const old = s.book.insertSheet('sessions');
  old.getRange(1, 1, 1, 3).setValues([['pid', 'completed', 'reconsent']]);
  old.getRange(2, 1, 1, 3).setValues([[B, 1, 1]]);
  s.send(finish(A, 1));
  got = s.book.records('sessions');
  check('없는 열은 오른쪽에 덧붙이고, 있던 줄은 그대로 둔다',
    old.cells[0].slice(0, 4).join(',') === 'pid,completed,reconsent,dev' && got.length === 2 && got[0].pid === B &&
    same(got[0].completed, 1) && got[1].pid === A && same(got[1].reconsent, 1) && got[1].q_how === '번갈아 찼어요', old.cells[0].join(','));
  reply = s.send(withdraw(B));
  check('열 순서가 달라도 사람을 찾아 고쳐 쓴다', reply.ok && same(of(s.book.records('sessions'), B)[0].reconsent, 0) &&
    s.book.records('sessions').length === 2);

  // ----- 개발용 표시 -----
  s = loadServer(options);
  const dev = quarter(A, rowsA, 1, N, 1);
  dev.dev = 1;
  s.send(dev);
  check('개발용 기록에는 표시가 붙는다', s.book.records('trials').every(function (r) { return same(r.dev, 1); }) &&
    same(s.book.records('sessions')[0].dev, 1));
}

tag = '[글자로 남는 시트] ';
runAll({});
tag = '[숫자로 남는 시트] ';
runAll({ keepNumbers: true });

const failed = results.filter(function (r) { return !r.ok; });
failed.forEach(function (r) {
  console.log('실패 ' + r.name + (r.detail ? ' → ' + r.detail.slice(0, 300) : ''));
});
if (failed.length) {
  console.log('서버 코드 검사: ' + results.length + '건 중 실패 ' + failed.length + '건');
  process.exit(1);
}
console.log('서버 코드 검사: ' + results.length + '건 모두 통과');
