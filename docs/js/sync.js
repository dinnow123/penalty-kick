/* 기록을 서버에 올리는 곳. 올리지 못한 것은 이 기기에 적어 두었다가 다시 보낸다.
   저장 주소(설정의 endpoint)가 비어 있으면 아무것도 하지 않는다.
   같은 것을 두 번 보내도 괜찮다(받는 쪽이 이미 있는 판은 건너뛴다). */
(function (root) {
  'use strict';

  var KEY = 'outbox';
  var RETRY_MS = [3000, 8000, 20000, 45000, 90000];   // 실패한 뒤 다시 보내기까지 기다리는 시간
  var FAST_RETRY_MS = 60;                              // 개발용 빠른 진행일 때
  var TIMEOUT_MS = 40000;                              // 답을 기다리는 시간
  var MAX_FAILS = 30;                                  // 연달아 이만큼 실패하면 쉰다(화면이 다시 보이거나 연결이 돌아오면 다시 보낸다)
  var BEACON_GAP_MS = 15000;
  var KEEPALIVE_LIMIT = 50000;                         // 창을 닫아도 끝까지 보내 달라고 할 수 있는 크기

  var endpoint = '';
  var store = null;
  var fast = false;
  var queue = [];       // 보낼 것(오래된 것부터)
  var busy = null;      // 지금 보내고 있는 것
  var timer = 0;
  var fails = 0;        // 연달아 실패한 횟수
  var turn = 0;         // 실패하면 다음 것부터 보내 본다(하나가 막혀도 나머지는 가게)
  var plain = false;    // 창을 닫아도 끝까지 보내는 방식이 답 없이 멈춘 적이 있으면 그 방식을 다시 쓰지 않는다
  var lastBeacon = 0;
  var stats = { sent: 0, failed: 0, dropped: 0, beacons: 0, error: '' };
  var watcher = null;

  function persist() {
    if (!store) return;
    if (queue.length) store.writeText(KEY, JSON.stringify(queue));
    else store.eraseText(KEY);
  }

  function load() {
    queue = [];
    var text = store ? store.readText(KEY) : null;
    if (!text) return;
    try {
      var list = JSON.parse(text);
      for (var i = 0; list && i < list.length; i++) {
        if (list[i] && typeof list[i] === 'object' && list[i].pid && list[i].kind) queue.push(list[i]);
      }
    } catch (e) {
      queue = [];
    }
  }

  function notify() {
    if (watcher) {
      try {
        watcher(Sync.status());
      } catch (e) { /* 무시 */ }
    }
  }

  /* 글 하나를 보내고, 끝나면 done(성공 여부, 받은 답, 실패한 까닭)을 한 번만 부른다.
     attempt는 연달아 실패한 횟수다. 처음에는 창을 닫아도 끝까지 보내는 방식으로 보내고,
     실패한 뒤에는 방식을 바꿔 가며 보낸다(브라우저에 따라 되는 방식이 다를 수 있어서). */
  function post(text, attempt, done) {
    var finished = false;
    var clock = 0;
    var controller = null;
    var xhr = null;

    function end(ok, reply, why) {
      if (finished) return;
      finished = true;
      if (clock) root.clearTimeout(clock);
      done(ok, reply, why);
    }

    function read(back) {
      var reply = null;
      try {
        reply = JSON.parse(back);
      } catch (e) {
        reply = null;
      }
      if (reply && reply.ok === true) end(true, reply, '');
      else end(false, reply, reply && reply.error ? String(reply.error).slice(0, 60) : 'reply');
    }

    clock = root.setTimeout(function () {
      clock = 0;
      if (attempt === 0) plain = true;
      end(false, null, 'timeout');
      try {
        if (controller) controller.abort();
        if (xhr) xhr.abort();
      } catch (e) { /* 무시 */ }
    }, TIMEOUT_MS);

    try {
      // 글 형식을 text/plain으로 보내야 브라우저가 미리 묻는 요청 없이 바로 보낸다
      if (typeof root.fetch === 'function' && attempt % 3 !== 2) {
        var options = {
          method: 'POST', body: text, credentials: 'omit', redirect: 'follow',
          headers: { 'Content-Type': 'text/plain;charset=utf-8' }
        };
        if (attempt === 0 && !plain && text.length < KEEPALIVE_LIMIT) options.keepalive = true;
        if (typeof root.AbortController === 'function') {
          controller = new root.AbortController();
          options.signal = controller.signal;
        }
        root.fetch(endpoint, options).then(function (res) {
          if (!res.ok) {
            end(false, null, 'http ' + res.status);
            return null;
          }
          return res.text().then(read);
        }).then(null, function () {
          end(false, null, 'network');
        });
      } else {
        xhr = new root.XMLHttpRequest();
        xhr.open('POST', endpoint, true);
        xhr.setRequestHeader('Content-Type', 'text/plain;charset=utf-8');
        xhr.onload = function () {
          if (xhr.status >= 200 && xhr.status < 300) read(xhr.responseText);
          else end(false, null, 'http ' + xhr.status);
        };
        xhr.onerror = function () {
          end(false, null, 'network');
        };
        xhr.send(text);
      }
    } catch (e) {
      end(false, null, 'send');
    }
  }

  function retryDelay() {
    if (fast) return FAST_RETRY_MS;
    return RETRY_MS[Math.min(fails, RETRY_MS.length) - 1];
  }

  function flush() {
    if (!endpoint || busy || !queue.length) return;
    if (timer) {
      root.clearTimeout(timer);
      timer = 0;
    }
    var item = queue[turn % queue.length];
    busy = item;
    post(JSON.stringify(item), fails, function (ok, reply, why) {
      busy = null;
      var gone = ok || !!(reply && reply.drop);   // drop: 다시 보내도 받지 않겠다는 답
      if (gone) {
        var at = queue.indexOf(item);
        if (at >= 0) {
          queue.splice(at, 1);
          persist();
        }
        if (ok) {
          stats.sent += 1;
        } else {
          stats.dropped += 1;
          stats.error = why;
        }
        fails = 0;
        turn = 0;
        notify();
        flush();
        return;
      }
      stats.failed += 1;
      stats.error = why;
      fails += 1;
      turn += 1;
      notify();
      if (fails <= MAX_FAILS) {
        timer = root.setTimeout(function () {
          timer = 0;
          flush();
        }, retryDelay());
      }
    });
  }

  var Sync = {
    init: function (address, storage, options) {
      endpoint = (typeof address === 'string' && address.indexOf('http') === 0) ? address : '';
      store = storage || null;
      fast = !!(options && options.fast);
      load();
    },

    on: function () {
      return !!endpoint;
    },

    push: function (body) {
      if (!endpoint) return;
      queue.push(body);
      persist();
      notify();
      flush();
    },

    // 한 사람의 것 가운데 아직 보내지 않은 것을 버린다.
    forget: function (pid) {
      var kept = [];
      for (var i = 0; i < queue.length; i++) {
        if (queue[i].pid !== pid) kept.push(queue[i]);
      }
      queue = kept;
      persist();
      notify();
    },

    clear: function () {
      queue = [];
      persist();
      notify();
    },

    // 화면이 다시 보이거나 연결이 돌아왔을 때: 기다리지 않고 바로 다시 보낸다.
    wake: function () {
      fails = 0;
      flush();
    },

    // 화면을 떠날 때: 아직 못 보낸 것을 한 번 더 던져 본다(답은 받지 못하므로 목록에는 그대로 둔다).
    lastChance: function () {
      var nav = root.navigator;
      if (!endpoint || !queue.length || !nav || typeof nav.sendBeacon !== 'function' || typeof root.Blob !== 'function') return;
      var now = Date.now();
      if (now - lastBeacon < BEACON_GAP_MS) return;
      lastBeacon = now;
      for (var i = 0; i < queue.length && i < 6; i++) {
        if (queue[i] === busy) continue;
        try {
          if (nav.sendBeacon(endpoint, new root.Blob([JSON.stringify(queue[i])], { type: 'text/plain;charset=utf-8' }))) {
            stats.beacons += 1;
          }
        } catch (e) { /* 무시 */ }
      }
    },

    status: function () {
      return {
        on: !!endpoint, pending: queue.length, busy: !!busy,
        sent: stats.sent, failed: stats.failed, dropped: stats.dropped, beacons: stats.beacons, error: stats.error
      };
    },

    watch: function (fn) {
      watcher = fn;
    }
  };

  root.PKSync = Sync;
})(typeof self !== 'undefined' ? self : this);
