/* 게임의 올리기 코드(docs/js/sync.js)를 가짜 브라우저 환경에서 돌려 보는 검사.

   node tests/check_sync.js

   시계와 통신을 가짜로 바꿔서, 브라우저로는 오래 걸리거나 만들기 어려운 상황을 확인한다:
   다시 보내기까지 기다리는 시간, 답이 영영 안 오는 요청, 보내는 방식 바꾸기, 하나가 막혔을 때 나머지 보내기.
   끝나는 값: 0 = 모두 통과, 1 = 실패 있음 */

'use strict';

const fs = require('fs');
const path = require('path');
const vm = require('vm');

const SOURCE = fs.readFileSync(path.join(__dirname, '..', 'docs', 'js', 'sync.js'), 'utf8');
const ADDRESS = 'http' + '://저장.주소/exec';
const OK = { body: '{"ok":true}' };

const results = [];

function check(name, ok, detail) {
  results.push({ name: name, ok: !!ok, detail: detail === undefined ? '' : String(detail) });
}

function settle() {
  return new Promise(function (resolve) { setImmediate(function () { setImmediate(resolve); }); });
}

function makeStore(initial) {
  const data = Object.assign({}, initial || {});
  return {
    data: data,
    readText: function (name) { return Object.prototype.hasOwnProperty.call(data, name) ? data[name] : null; },
    writeText: function (name, text) { data[name] = text; return true; },
    eraseText: function (name) { delete data[name]; }
  };
}

/* 가짜 브라우저. policy(call, 몇 번째)가 요청마다 어떻게 될지 정한다:
   { body }  그 글이 답으로 온다 / { status }  그 상태로 답이 온다 / 'reject'  연결 실패 / 'hang'  답이 영영 안 온다 */
function makeWorld(policy, options) {
  options = options || {};
  const timers = [];
  let now = 1000000;
  let serial = 0;
  const calls = [];
  const world = {
    calls: calls,
    setTimeout: function (fn, ms) {
      serial += 1;
      timers.push({ id: serial, at: now + ms, fn: fn });
      return serial;
    },
    clearTimeout: function (id) {
      const at = timers.findIndex(function (t) { return t.id === id; });
      if (at >= 0) timers.splice(at, 1);
    },
    Date: { now: function () { return now; } },
    Blob: function (parts, info) {
      this.text = parts.join('');
      this.type = info.type;
    },
    navigator: {}
  };
  if (!options.noBeacon) {
    world.navigator.sendBeacon = function (address, blob) {
      calls.push({ via: 'beacon', address: address, body: blob.text, type: blob.type });
      return true;
    };
  }
  if (!options.noFetch) {
    world.fetch = function (address, opts) {
      const call = {
        via: 'fetch', address: address, method: opts.method, body: opts.body, keepalive: opts.keepalive === true,
        type: opts.headers['Content-Type'], credentials: opts.credentials, redirect: opts.redirect, aborted: false
      };
      calls.push(call);
      const plan = policy(call, calls.length);
      if (plan === 'hang') {
        return new Promise(function (resolve, reject) {
          if (opts.signal) {
            opts.signal.onabort = function () {
              call.aborted = true;
              reject(new Error('aborted'));
            };
          }
        });
      }
      if (plan === 'reject') return Promise.reject(new TypeError('Failed to fetch'));
      const status = plan.status || 200;
      return Promise.resolve({
        ok: status >= 200 && status < 300, status: status,
        text: function () { return Promise.resolve(plan.body || ''); }
      });
    };
    world.AbortController = function () {
      const signal = { onabort: null };
      this.signal = signal;
      this.abort = function () { if (signal.onabort) signal.onabort(); };
    };
  }
  world.XMLHttpRequest = function () {
    const x = this;
    const headers = {};
    x.open = function (method, address) {
      x.method = method;
      x.address = address;
    };
    x.setRequestHeader = function (key, value) { headers[key] = value; };
    x.abort = function () { x.call.aborted = true; };
    x.send = function (body) {
      x.call = { via: 'xhr', address: x.address, method: x.method, body: body, type: headers['Content-Type'], keepalive: false, aborted: false };
      calls.push(x.call);
      const plan = policy(x.call, calls.length);
      if (plan === 'hang') return;
      setImmediate(function () {
        if (plan === 'reject') {
          x.onerror();
          return;
        }
        x.status = plan.status || 200;
        x.responseText = plan.body || '';
        x.onload();
      });
    };
  };
  world.self = world;
  vm.createContext(world);
  vm.runInContext(SOURCE, world, { filename: 'sync.js' });
  world.Sync = world.PKSync;
  world.pendingTimers = function () { return timers.length; };
  world.nextDelay = function () {
    return timers.length ? Math.min.apply(null, timers.map(function (t) { return t.at; })) - now : -1;
  };
  // 시계를 ms만큼 돌린다. 그 사이에 울릴 것은 차례대로 울린다.
  world.advance = async function (ms) {
    const target = now + ms;
    await settle();
    for (;;) {
      timers.sort(function (a, b) { return a.at - b.at || a.id - b.id; });
      if (!timers.length || timers[0].at > target) break;
      const t = timers.shift();
      now = t.at;
      t.fn();
      await settle();
    }
    now = target;
    await settle();
  };
  return world;
}

function item(pid, kind, extra) {
  return Object.assign({ v: 1, pid: pid, dev: 0, kind: kind }, extra || {});
}

function kinds(world) {
  return world.calls.map(function (c) { return c.via + ':' + JSON.parse(c.body).kind + (c.keepalive ? '+' : ''); }).join(' ');
}

(async function () {
  let w, store, st;

  // ----- 저장 주소가 없을 때 -----
  for (const address of ['', undefined, null, 'ftp' + '://x', 42]) {
    store = makeStore();
    w = makeWorld(function () { return OK; });
    w.Sync.init(address, store);
    w.Sync.push(item('A', 'quarter'));
    w.Sync.wake();
    w.Sync.lastChance();
    await w.advance(100000);
    check('저장 주소가 없으면(' + String(address) + ') 보내지도 쌓지도 않는다',
      !w.Sync.on() && w.calls.length === 0 && w.Sync.status().pending === 0 && Object.keys(store.data).length === 0);
  }

  // ----- 정상 -----
  store = makeStore();
  w = makeWorld(function () { return OK; });
  const seen = [];
  w.Sync.init(ADDRESS, store);
  w.Sync.watch(function (s) { seen.push(s.pending); });
  w.Sync.push(item('A', 'quarter', { trials: { q: 1 } }));
  check('보내기 전에 먼저 이 기기에 적어 둔다', JSON.parse(store.data.outbox).length === 1 && w.Sync.status().busy);
  w.Sync.push(item('A', 'quarter', { trials: { q: 2 } }));
  w.Sync.push(item('A', 'finish'));
  check('한 번에 하나씩 보낸다', w.calls.length === 1);
  await w.advance(0);
  st = w.Sync.status();
  check('쌓인 것을 오래된 것부터 차례로 보낸다',
    w.calls.map(function (c) { const b = JSON.parse(c.body); return b.kind + (b.trials ? b.trials.q : ''); }).join(' ') === 'quarter1 quarter2 finish' &&
    st.sent === 3 && st.pending === 0 && !st.busy, JSON.stringify(st));
  const first = w.calls[0];
  check('POST, text/plain, 쿠키 없이, 넘겨받는 주소를 따라가게 보낸다',
    first.via === 'fetch' && first.method === 'POST' && first.type === 'text/plain;charset=utf-8' && first.credentials === 'omit' &&
    first.redirect === 'follow' && first.address === ADDRESS, JSON.stringify(first));
  check('처음에는 창을 닫아도 끝까지 보내는 방식으로 보낸다', w.calls.every(function (c) { return c.keepalive; }));
  check('다 보내면 적어 둔 목록을 지운다', store.data.outbox === undefined);
  check('상태가 바뀔 때마다 알려 준다', seen.join(' ') === '1 2 3 2 1 0', seen.join(' '));
  check('기다리는 시계가 남아 있지 않다', w.pendingTimers() === 0, w.pendingTimers());
  w = makeWorld(function () { return OK; });
  w.Sync.init(ADDRESS, makeStore());
  w.Sync.push(item('A', 'quarter', { pad: new Array(60000).join('x') }));
  await w.advance(0);
  check('아주 큰 것은 보통 방식으로 보낸다', w.calls.length === 1 && !w.calls[0].keepalive && w.Sync.status().sent === 1);

  // ----- 실패하면 기다렸다가 다시 -----
  store = makeStore();
  w = makeWorld(function () { return 'reject'; });
  w.Sync.init(ADDRESS, store);
  w.Sync.push(item('A', 'finish'));
  await w.advance(0);
  const waits = [];
  const ways = [];
  for (let i = 0; i < 40 && w.pendingTimers(); i++) {
    const wait = w.nextDelay();
    waits.push(wait);
    await w.advance(wait - 1);
    const before = w.calls.length;
    await w.advance(1);
    if (w.calls.length !== before + 1) waits.push('안 보냄');
    ways.push(w.calls[w.calls.length - 1].via + (w.calls[w.calls.length - 1].keepalive ? '+' : ''));
  }
  check('기다리는 시간이 3초, 8초, 20초, 45초, 그 뒤로 90초씩이다',
    waits.slice(0, 7).join(' ') === '3000 8000 20000 45000 90000 90000 90000' && waits.every(function (x) { return typeof x === 'number'; }), waits.join(' '));
  check('서른 번 다시 보내고도 안 되면 쉰다', w.calls.length === 31 && w.pendingTimers() === 0 && w.Sync.status().failed === 31, w.calls.length);
  check('실패한 뒤에는 방식을 바꿔 가며 보낸다(보통 방식, 예전 방식)',
    w.calls[0].keepalive && ways.slice(0, 6).join(' ') === 'fetch xhr fetch fetch xhr fetch', ways.slice(0, 6).join(' '));
  check('못 보낸 것은 그대로 적혀 있다', JSON.parse(store.data.outbox).length === 1 && w.Sync.status().pending === 1 && w.Sync.status().error === 'network');
  w.Sync.wake();
  await w.advance(0);
  check('화면이 다시 보이거나 연결이 돌아오면 바로 다시 보낸다', w.calls.length === 32 && w.calls[31].keepalive && w.nextDelay() === 3000, w.nextDelay());
  w.Sync.wake();
  await w.advance(0);
  check('기다리는 중에 깨우면 기다리지 않고 보낸다', w.calls.length === 33 && w.pendingTimers() === 1);

  // ----- 실패의 여러 모양 -----
  const replies = [{ status: 500 }, { body: '<html>로그인</html>' }, { body: '{"ok":false,"error":"Lock timeout"}' }, { body: '' }, { body: 'null' }, OK];
  w = makeWorld(function (call, n) { return replies[n - 1]; });
  w.Sync.init(ADDRESS, makeStore(), { fast: true });
  w.Sync.push(item('A', 'finish'));
  const errors = [];
  w.Sync.watch(function (s) { if (s.error && errors[errors.length - 1] !== s.error) errors.push(s.error); });
  await w.advance(10000);
  st = w.Sync.status();
  check('오류 답, 엉뚱한 페이지, 처리 못 했다는 답, 빈 답은 모두 실패로 보고 다시 보낸다',
    st.sent === 1 && st.failed === 5 && st.pending === 0 && errors.join(' | ') === 'http 500 | reply | Lock timeout | reply', errors.join(' | '));
  check('빠른 진행(개발용)에서는 금방 다시 보낸다', w.calls.length === 6);

  // ----- 받지 않겠다는 답 -----
  store = makeStore();
  w = makeWorld(function (call) {
    return JSON.parse(call.body).pid === 'BAD' ? { body: '{"ok":false,"drop":true,"error":"pid"}' } : OK;
  });
  w.Sync.init(ADDRESS, store);
  w.Sync.push(item('BAD', 'quarter'));
  w.Sync.push(item('A', 'finish'));
  await w.advance(0);
  st = w.Sync.status();
  check('다시 보내도 받지 않겠다는 답이 오면 버리고 다음 것을 보낸다',
    st.dropped === 1 && st.sent === 1 && st.pending === 0 && st.failed === 0 && w.calls.length === 2 && store.data.outbox === undefined, JSON.stringify(st));

  // ----- 하나가 계속 막힐 때 -----
  w = makeWorld(function (call) { return JSON.parse(call.body).pid === 'STUCK' ? 'reject' : OK; });
  w.Sync.init(ADDRESS, makeStore());
  w.Sync.push(item('STUCK', 'quarter'));
  w.Sync.push(item('B', 'quarter'));
  w.Sync.push(item('C', 'finish'));
  await w.advance(3000);
  await w.advance(3000);
  st = w.Sync.status();
  check('맨 앞의 것이 계속 실패해도 뒤의 것들은 올라간다', st.sent === 2 && st.pending === 1 &&
    w.calls.filter(function (c) { return JSON.parse(c.body).pid !== 'STUCK'; }).length === 2, kinds(w) + ' ' + JSON.stringify(st));

  // ----- 답이 영영 안 올 때 -----
  let hung = true;
  w = makeWorld(function () { return hung ? 'hang' : OK; });
  w.Sync.init(ADDRESS, makeStore());
  w.Sync.push(item('A', 'quarter'));
  w.Sync.push(item('A', 'finish'));
  await w.advance(39999);
  check('40초까지는 답을 기다린다', w.calls.length === 1 && w.Sync.status().busy && w.Sync.status().failed === 0);
  await w.advance(1);
  st = w.Sync.status();
  check('40초가 지나면 그만 기다리고 실패로 본다', st.failed === 1 && st.error === 'timeout' && !st.busy && w.calls[0].aborted, JSON.stringify(st));
  hung = false;
  await w.advance(3000);
  st = w.Sync.status();
  check('그 뒤에는 다시 보내서 올린다', st.sent === 2 && st.pending === 0, JSON.stringify(st));
  w.Sync.push(item('A', 'quarter'));
  await w.advance(0);
  check('답 없이 멈춘 적이 있으면 그 방식은 다시 쓰지 않는다',
    w.calls.length === 4 && w.calls[0].keepalive && !w.calls[1].keepalive && !w.calls[2].keepalive && !w.calls[3].keepalive, kinds(w));
  hung = true;
  w = makeWorld(function () { return 'hang'; }, { noFetch: true });
  w.Sync.init(ADDRESS, makeStore());
  w.Sync.push(item('A', 'finish'));
  await w.advance(40000);
  check('예전 방식으로 보낸 요청도 40초가 지나면 끊는다', w.calls[0].via === 'xhr' && w.calls[0].aborted && w.Sync.status().failed === 1);

  // ----- 예전 브라우저 -----
  w = makeWorld(function () { return OK; }, { noFetch: true, noBeacon: true });
  w.Sync.init(ADDRESS, makeStore());
  w.Sync.push(item('A', 'quarter'));
  w.Sync.push(item('A', 'finish'));
  await w.advance(0);
  check('fetch가 없으면 예전 방식(XMLHttpRequest)으로 보낸다',
    w.calls.length === 2 && w.calls.every(function (c) { return c.via === 'xhr' && c.method === 'POST' && c.type === 'text/plain;charset=utf-8'; }) &&
    w.Sync.status().sent === 2);
  let threw = false;
  try {
    w.Sync.lastChance();
  } catch (e) {
    threw = true;
  }
  check('떠날 때 던지는 기능이 없는 브라우저에서도 오류가 나지 않는다', !threw);

  // ----- 창을 닫았다 다시 열기 -----
  store = makeStore();
  w = makeWorld(function () { return 'reject'; });
  w.Sync.init(ADDRESS, store);
  w.Sync.push(item('A', 'quarter', { trials: { q: 3 } }));
  w.Sync.push(item('A', 'finish'));
  await w.advance(0);
  w = makeWorld(function () { return OK; });
  w.Sync.init(ADDRESS, store);
  check('다시 열면 적어 둔 목록을 읽어 온다', w.Sync.status().pending === 2 && w.calls.length === 0);
  w.Sync.wake();
  await w.advance(0);
  check('읽어 온 것을 보낸다', w.Sync.status().sent === 2 && kinds(w) === 'fetch:quarter+ fetch:finish+' && store.data.outbox === undefined, kinds(w));
  for (const text of ['{깨진 글', '"글자"', '{"a":1}', '[1,"x",null,{"kind":"finish"},{"pid":"A"}]', '']) {
    w = makeWorld(function () { return OK; });
    threw = false;
    try {
      w.Sync.init(ADDRESS, makeStore({ outbox: text }));
      w.Sync.wake();
    } catch (e) {
      threw = true;
    }
    await w.advance(0);
    check('적어 둔 목록이 깨져 있으면(' + text.slice(0, 8) + ') 버리고 그대로 진행한다', !threw && w.Sync.status().pending === 0 && w.calls.length === 0);
  }

  // ----- 한 사람 것 버리기 -----
  let release = null;
  w = makeWorld(function (call, n) { return n === 1 ? 'hang' : OK; });
  w.fetch = (function (real) {
    return function (address, opts) {
      if (w.calls.length === 0) {
        w.calls.push({ via: 'fetch', body: opts.body, keepalive: !!opts.keepalive });
        return new Promise(function (resolve) {
          release = function () { resolve({ ok: true, status: 200, text: function () { return Promise.resolve('{"ok":true}'); } }); };
        });
      }
      return real(address, opts);
    };
  })(w.fetch);
  store = makeStore();
  w.Sync.init(ADDRESS, store);
  w.Sync.push(item('GONE', 'quarter', { trials: { q: 1 } }));
  w.Sync.push(item('GONE', 'quarter', { trials: { q: 2 } }));
  w.Sync.push(item('STAY', 'quarter'));
  await w.advance(0);
  w.Sync.forget('GONE');
  check('한 사람의 것만 목록에서 버린다', w.Sync.status().pending === 1 && JSON.parse(store.data.outbox)[0].pid === 'STAY' && w.Sync.status().busy);
  w.Sync.push(item('GONE', 'withdraw'));
  release();
  await w.advance(0);
  st = w.Sync.status();
  check('보내던 중에 버린 것의 답이 와도 문제없이 나머지를 보낸다',
    st.pending === 0 && st.sent === 3 && w.calls.slice(1).map(function (c) { return JSON.parse(c.body).pid + ':' + JSON.parse(c.body).kind; }).join(' ') === 'STAY:quarter GONE:withdraw',
    JSON.stringify(st));
  w.Sync.push(item('A', 'finish'));
  w.Sync.clear();
  check('목록 비우기', w.Sync.status().pending === 0 && store.data.outbox === undefined);

  // ----- 화면을 떠날 때 -----
  w = makeWorld(function (call, n) { return n === 1 ? 'hang' : 'reject'; });
  w.Sync.init(ADDRESS, makeStore());
  w.Sync.push(item('A', 'quarter', { trials: { q: 1 } }));
  w.Sync.push(item('A', 'quarter', { trials: { q: 2 } }));
  w.Sync.push(item('A', 'finish'));
  await w.advance(0);
  w.Sync.lastChance();
  let beacons = w.calls.filter(function (c) { return c.via === 'beacon'; });
  check('떠날 때: 보내는 중인 것은 빼고 나머지를 던진다',
    beacons.length === 2 && beacons.map(function (c) { const b = JSON.parse(c.body); return b.kind + (b.trials ? b.trials.q : ''); }).join(' ') === 'quarter2 finish' &&
    beacons[0].type === 'text/plain;charset=utf-8' && beacons[0].address === ADDRESS && w.Sync.status().beacons === 2, kinds(w));
  check('던진 것은 답을 모르니 목록에 그대로 둔다', w.Sync.status().pending === 3);
  w.Sync.lastChance();
  await w.advance(14000);
  w.Sync.lastChance();
  check('연달아 떠나도 15초 안에는 다시 던지지 않는다', w.calls.filter(function (c) { return c.via === 'beacon'; }).length === 2);
  await w.advance(1000);
  w.Sync.lastChance();
  check('15초가 지나면 다시 던진다', w.calls.filter(function (c) { return c.via === 'beacon'; }).length === 4);
  w = makeWorld(function () { return OK; });
  w.Sync.init(ADDRESS, makeStore());
  w.Sync.lastChance();
  check('남은 것이 없으면 던지지 않는다', w.calls.length === 0);

  // ----- 알림 받는 쪽이 오류를 내도 -----
  w = makeWorld(function () { return OK; });
  w.Sync.init(ADDRESS, makeStore());
  w.Sync.watch(function () { throw new Error('화면 쪽 오류'); });
  threw = false;
  try {
    w.Sync.push(item('A', 'finish'));
    await w.advance(0);
  } catch (e) {
    threw = true;
  }
  check('알림을 받는 쪽에서 오류가 나도 보내기는 계속된다', !threw && w.Sync.status().sent === 1);

  const failed = results.filter(function (r) { return !r.ok; });
  failed.forEach(function (r) {
    console.log('실패 ' + r.name + (r.detail ? ' → ' + r.detail.slice(0, 300) : ''));
  });
  if (failed.length) {
    console.log('올리기 코드 검사: ' + results.length + '건 중 실패 ' + failed.length + '건');
    process.exit(1);
  }
  console.log('올리기 코드 검사: ' + results.length + '건 모두 통과');
})().catch(function (e) {
  console.log('중단: ' + (e && e.stack ? e.stack : e));
  process.exit(1);
});
