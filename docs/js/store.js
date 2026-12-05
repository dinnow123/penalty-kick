/* 이 기기에 진행 상태를 적어 두는 곳. 새로고침하거나 다른 앱에 다녀와도 이어서 할 수 있게 한다.
   저장소를 쓸 수 없는 브라우저에서는 메모리에만 두고 그대로 진행한다(이어 하기만 안 된다). */
(function (root) {
  'use strict';

  var prefix = 'pk1.';
  var usable = false;
  var memory = {};

  function probe() {
    try {
      var key = prefix + 'probe';
      root.localStorage.setItem(key, '1');
      root.localStorage.removeItem(key);
      return true;
    } catch (e) {
      return false;
    }
  }

  function read(name) {
    if (usable) {
      try {
        return root.localStorage.getItem(prefix + name);
      } catch (e) {
        usable = false;
      }
    }
    return Object.prototype.hasOwnProperty.call(memory, name) ? memory[name] : null;
  }

  function write(name, value) {
    memory[name] = value;
    if (!usable) return false;
    try {
      root.localStorage.setItem(prefix + name, value);
      return true;
    } catch (e) {
      return false;
    }
  }

  function erase(name) {
    delete memory[name];
    if (!usable) return;
    try {
      root.localStorage.removeItem(prefix + name);
    } catch (e) { /* 무시 */ }
  }

  // 한 판을 짧은 글자열로: "슛 골키퍼 이탈" 세 숫자 + 제시 시각 + 터치까지 걸린 시간 + 방향을 정한 뒤 제시까지의 시간(36진수)
  function packTrial(row) {
    return '' + row.shot + row.keeper + (row.away ? 1 : 0) + '.' +
      Math.max(0, row.shown_ms).toString(36) + '.' +
      Math.max(0, row.rt_ms).toString(36) + '.' +
      Math.max(0, row.shown_ms - row.decided_ms).toString(36);
  }

  function unpackTrial(text) {
    var parts = text.split('.');
    if (parts.length !== 4 || parts[0].length !== 3) return null;
    var shot = parts[0].charCodeAt(0) - 48;
    var keeper = parts[0].charCodeAt(1) - 48;
    var away = parts[0].charCodeAt(2) - 48;
    var shown = parseInt(parts[1], 36);
    var rt = parseInt(parts[2], 36);
    var lead = parseInt(parts[3], 36);
    if ((shot !== 0 && shot !== 1) || (keeper !== 0 && keeper !== 1) || isNaN(shown) || isNaN(rt) || isNaN(lead)) return null;
    return { shot: shot, keeper: keeper, away: away ? 1 : 0, shown_ms: shown, rt_ms: rt, touch_ms: shown + rt, decided_ms: shown - lead };
  }

  var cache = {};   // 쿼터별로 지금까지 적은 글자열

  var Store = {
    init: function (namespace) {
      prefix = namespace;
      memory = {};
      cache = {};
      usable = probe();
      return usable;
    },

    persistent: function () {
      return usable;
    },

    loadSession: function () {
      var text = read('session');
      if (!text) return null;
      try {
        var data = JSON.parse(text);
        return (data && typeof data === 'object') ? data : null;
      } catch (e) {
        return null;
      }
    },

    saveSession: function (session) {
      return write('session', JSON.stringify(session));
    },

    appendTrial: function (q, row) {
      var key = 't' + q;
      if (cache[key] === undefined) cache[key] = read(key) || '';
      cache[key] += (cache[key] ? ',' : '') + packTrial(row);
      return write(key, cache[key]);
    },

    /* 적어 둔 판들을 쿼터 순서대로 돌려준다.
       읽을 수 없는 판이 나오면 거기서 멈추고, 그 뒤에 적힌 것은 지운다(이어서 적을 때 순서가 어긋나지 않게). */
    loadTrials: function (firstQuarter, lastQuarter, perQuarter) {
      var out = [];
      var stopped = false;
      for (var q = firstQuarter; q <= lastQuarter; q++) {
        var key = 't' + q;
        if (stopped) {
          erase(key);
          delete cache[key];
          continue;
        }
        var text = read(key) || '';
        var items = text ? text.split(',') : [];
        var kept = [];
        for (var i = 0; i < items.length && kept.length < perQuarter; i++) {
          var entry = unpackTrial(items[i]);
          if (!entry) break;
          kept.push(items[i]);
          out.push(entry);
        }
        var clean = kept.join(',');
        if (clean !== text) write(key, clean);
        cache[key] = clean;
        if (kept.length < perQuarter) stopped = true;
      }
      return out;
    },

    clearTrials: function () {
      for (var q = 1; q <= 4; q++) erase('t' + q);
      cache = {};
    },

    clearAll: function () {
      Store.clearTrials();
      erase('session');
    },

    // 그 밖에 적어 둘 것(아직 올리지 못한 기록의 목록 등)
    readText: function (name) {
      return read(name);
    },

    writeText: function (name, text) {
      return write(name, text);
    },

    eraseText: function (name) {
      erase(name);
    }
  };

  root.PKStore = Store;
})(typeof self !== 'undefined' ? self : this);
