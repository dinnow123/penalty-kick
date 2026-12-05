/* 게임 규칙: 난수, 예측기, 골키퍼 결정, 결과 코드.
   화면과 무관한 계산만 담는다. 같은 입력이면 언제나 같은 결과가 나온다. */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) {
    module.exports = factory();
  } else {
    root.PKCore = factory();
  }
})(typeof self !== 'undefined' ? self : this, function () {
  'use strict';

  var N_QUARTERS = 4;
  var TRIALS_PER_QUARTER = 150;
  var BLOCK_SIZE = 30;
  var PRACTICE_TRIALS = 5;
  var PRACTICE_SAVES = 2;
  var PREDICTOR_WINDOW = 150;   // 예측기가 세는 범위: 최근 150판
  // 문맥을 쓰는 기준: 두 쪽 횟수의 차이² >= KEEPER_MIN_CHI × 본 횟수일 때만 그 문맥으로 정하고,
  // 못 미치면 더 짧은 문맥으로 내려간다. 끝까지 못 미치면 무작위('rand').
  var KEEPER_MIN_CHI = 1;
  var STREAM_P1 = 0;
  var STREAM_SCHEDULE = 3;
  var STREAM_PRACTICE = 4;
  var PREDICTOR_SPECS = [['P1', 1, false], ['P2', 2, false], ['P3', 3, true]];
  var KEEPER_BY_QUARTER = { 1: null, 2: 'P1', 3: 'P3', 4: null };

  // ---------- 난수 ----------

  function Mulberry32(seed) {
    this.state = seed >>> 0;
  }
  Mulberry32.prototype.nextU32 = function () {
    this.state = (this.state + 0x6D2B79F5) >>> 0;
    var a = this.state;
    var t = Math.imul(a ^ (a >>> 15), a | 1);
    t = (t + Math.imul(t ^ (t >>> 7), t | 61)) ^ t;
    return (t ^ (t >>> 14)) >>> 0;
  };
  Mulberry32.prototype.bit = function () {
    return this.nextU32() >>> 31;
  };
  Mulberry32.prototype.below = function (n) {
    return Math.floor(this.nextU32() * n / 4294967296);
  };
  Mulberry32.prototype.shuffle = function (items) {
    for (var i = items.length - 1; i > 0; i--) {
      var j = this.below(i + 1);
      var tmp = items[i];
      items[i] = items[j];
      items[j] = tmp;
    }
  };

  function fnv1a32(text) {
    var h = 0x811C9DC5;
    for (var i = 0; i < text.length; i++) {
      h ^= text.charCodeAt(i);
      h = Math.imul(h, 0x01000193);
    }
    return h >>> 0;
  }

  function subSeed(seed, index) {
    return new Mulberry32((seed + Math.imul(0x9E3779B9, index + 1)) >>> 0).nextU32();
  }

  // ---------- 예측기 ----------

  function pick(options, a, b, fallback) {
    if (options[a] !== undefined && options[a] !== null) return options[a];
    if (options[b] !== undefined && options[b] !== null) return options[b];
    return fallback;
  }

  function ContextPredictor(k, useOutcome, seed, options) {
    options = options || {};
    this.k = k;
    this.useOutcome = !!useOutcome;
    this.window = options.window || 0;
    // 옵션 이름은 Python과 같은 min_margin, min_chi도 받는다. 주지 않으면 1과 0(조금이라도 많은 쪽).
    this.minMargin = pick(options, 'minMargin', 'min_margin', 1);
    this.minChi = pick(options, 'minChi', 'min_chi', 0);
    this.rng = new Mulberry32(seed);
    this.levels = [];
    for (var j = k; j >= 0; j--) this.levels.push([j, this.useOutcome]);
    if (this.useOutcome) this.levels.push([0, false]);
    this.levelNames = [];
    this.counts = [];
    for (var i = 0; i < this.levels.length; i++) {
      var lv = this.levels[i];
      this.levelNames.push('k' + lv[0] + (lv[1] ? 'o' : ''));
      var size = 2 << (lv[0] + (lv[1] ? 1 : 0));
      var table = [];
      for (var c = 0; c < size; c++) table.push(0);
      this.counts.push(table);
    }
    this.levelNames.push('rand');
    this.n = 0;
    this.ctx = 0;
    this.lastOutcome = 0;
    this.queue = this.window ? [] : null;
    this.queueHead = 0;
    this.cachedKeys = null;
  }
  ContextPredictor.prototype.keys = function () {
    var keys = [];
    for (var i = 0; i < this.levels.length; i++) {
      var j = this.levels[i][0];
      var wo = this.levels[i][1];
      if (this.n < j || (wo && this.n < 1)) {
        keys.push(-1);
        continue;
      }
      var key = this.ctx & ((1 << j) - 1);
      if (wo) key = (key << 1) | this.lastOutcome;
      keys.push(key);
    }
    return keys;
  };
  ContextPredictor.prototype.predict = function () {
    var keys = this.keys();
    this.cachedKeys = keys;
    for (var li = 0; li < keys.length; li++) {
      var key = keys[li];
      if (key < 0) continue;
      var table = this.counts[li];
      var left = table[2 * key];
      var right = table[2 * key + 1];
      var diff = left - right;
      var side = 0;
      if (diff < 0) {
        diff = -diff;
        side = 1;
      }
      if (diff >= this.minMargin && diff * diff >= this.minChi * (left + right)) return [side, li];
    }
    return [this.rng.bit(), this.levels.length];
  };
  ContextPredictor.prototype.update = function (choice, outcome) {
    var keys = this.cachedKeys || this.keys();
    this.cachedKeys = null;
    var li;
    for (li = 0; li < keys.length; li++) {
      if (keys[li] >= 0) this.counts[li][2 * keys[li] + choice] += 1;
    }
    if (this.queue) {
      this.queue.push([keys, choice]);
      if (this.queue.length - this.queueHead > this.window) {
        var old = this.queue[this.queueHead];
        this.queue[this.queueHead] = null;
        this.queueHead += 1;
        for (li = 0; li < old[0].length; li++) {
          if (old[0][li] >= 0) this.counts[li][2 * old[0][li] + old[1]] -= 1;
        }
      }
    }
    this.ctx = this.k > 0 ? (((this.ctx << 1) | choice) & ((1 << this.k) - 1)) : 0;
    this.lastOutcome = outcome;
    this.n += 1;
  };

  // ---------- 미리 정해 두는 순서 ----------

  function blockSizes(n, block) {
    var sizes = [];
    for (var i = 0; i < Math.floor(n / block); i++) sizes.push(block);
    if (n % block) sizes.push(n % block);
    return sizes;
  }

  function makeSchedule(n, block, totalSaves, rng) {
    var sizes = blockSizes(n, block);
    var base = [];
    var frac = [];
    var sum = 0;
    var b;
    for (b = 0; b < sizes.length; b++) {
      base.push(Math.floor(totalSaves * sizes[b] / n));
      frac.push((totalSaves * sizes[b]) % n);
      sum += base[b];
    }
    var remainder = totalSaves - sum;
    var order = [];
    for (b = 0; b < sizes.length; b++) order.push(b);
    rng.shuffle(order);
    var saves = base.slice();
    var taken = [];
    for (b = 0; b < sizes.length; b++) taken.push(false);
    for (var r = 0; r < remainder; r++) {
      var best = -1;
      for (var oi = 0; oi < order.length; oi++) {
        var cand = order[oi];
        if (taken[cand]) continue;
        if (best < 0 || frac[cand] > frac[best]) best = cand;
      }
      taken[best] = true;
      saves[best] += 1;
    }
    var schedule = [];
    for (b = 0; b < sizes.length; b++) {
      var blk = [];
      var i;
      for (i = 0; i < saves[b]; i++) blk.push(1);
      for (i = saves[b]; i < sizes[b]; i++) blk.push(0);
      rng.shuffle(blk);
      for (i = 0; i < blk.length; i++) schedule.push(blk[i]);
    }
    return schedule;
  }

  function practiceSchedule(seed) {
    var rng = new Mulberry32(subSeed(seed, STREAM_PRACTICE));
    var sched = [];
    for (var i = 0; i < PRACTICE_TRIALS; i++) sched.push(i < PRACTICE_SAVES ? 1 : 0);
    rng.shuffle(sched);
    return sched;
  }

  // ---------- 판 진행 ----------

  function Engine(seed, options) {
    options = options || {};
    this.seed = seed >>> 0;
    this.n = options.nPerQuarter || TRIALS_PER_QUARTER;
    this.block = options.block || BLOCK_SIZE;
    var predictorOptions = options.predictorOptions || {};
    this.predictors = [];
    this.names = [];
    for (var i = 0; i < PREDICTOR_SPECS.length; i++) {
      var spec = PREDICTOR_SPECS[i];
      // 주지 않은 옵션은 기본값을 따른다. window에 0이나 null을 주면 첫 판부터 계속 쌓는다(대조용).
      var opts = { window: PREDICTOR_WINDOW, min_chi: KEEPER_MIN_CHI };
      var given = predictorOptions[spec[0]] || {};
      for (var key in given) {
        if (!Object.prototype.hasOwnProperty.call(given, key)) continue;
        // 같은 옵션을 다른 이름으로 준 경우에도 준 값이 기본값을 덮어쓰게 한다
        var name = key === 'minChi' ? 'min_chi' : (key === 'minMargin' ? 'min_margin' : key);
        opts[name] = given[key];
      }
      this.predictors.push(new ContextPredictor(spec[1], spec[2], subSeed(this.seed, STREAM_P1 + i), opts));
      this.names.push(spec[0]);
    }
    this.schedRng = new Mulberry32(subSeed(this.seed, STREAM_SCHEDULE));
    var q1Saves = Math.floor(this.n / 2);
    if (this.n % 2) q1Saves += this.schedRng.bit();
    this.schedules = { 1: makeSchedule(this.n, this.block, q1Saves, this.schedRng) };
    this.q = options.startQuarter || 1;
    this.t = 0;
    this.trial = 0;
    this.saves = { 1: 0, 2: 0, 3: 0, 4: 0 };
    this.played = { 1: 0, 2: 0, 3: 0, 4: 0 };
    this.plan = null;
  }
  Engine.prototype.finished = function () {
    return this.q > N_QUARTERS;
  };
  Engine.prototype.scheduleFor = function (q) {
    if (!this.schedules[q]) {
      var total = this.played[3] === this.n ? this.saves[3] : Math.floor(this.n / 2);
      this.schedules[q] = makeSchedule(this.n, this.block, total, this.schedRng);
    }
    return this.schedules[q];
  };
  // 터치 전에 부른다. 같은 판에서 다시 불러도 결과는 바뀌지 않는다.
  Engine.prototype.prepare = function () {
    if (this.plan) return this.plan;
    if (this.finished()) throw new Error('finished');
    var preds = [];
    var i;
    for (i = 0; i < this.predictors.length; i++) {
      var pr = this.predictors[i].predict();
      preds.push([pr[0], this.predictors[i].levelNames[pr[1]]]);
    }
    var keeperName = KEEPER_BY_QUARTER[this.q];
    var plan = { q: this.q, t: this.t + 1, trial: this.trial + 1, preds: preds };
    if (keeperName === null) {
      plan.mode = 'sched';
      plan.save = this.scheduleFor(this.q)[this.t];
      plan.keeper = null;
      plan.keeperLvl = '';
    } else {
      var chosen = preds[this.names.indexOf(keeperName)];
      plan.mode = keeperName;
      plan.save = null;
      plan.keeper = chosen[0];
      plan.keeperLvl = chosen[1];
    }
    this.plan = plan;
    return plan;
  };
  // 터치 뒤에 부른다. shot: 0 = 왼쪽, 1 = 오른쪽
  Engine.prototype.resolve = function (shot) {
    var plan = this.plan;
    if (!plan) throw new Error('prepare first');
    var keeper = plan.mode === 'sched' ? (plan.save ? shot : 1 - shot) : plan.keeper;
    var goal = keeper !== shot ? 1 : 0;
    var row = {
      q: plan.q, t: plan.t, trial: plan.trial, shot: shot, keeper: keeper, goal: goal,
      gk_mode: plan.mode, gk_plan: plan.save === null ? '' : (plan.save ? 'save' : 'goal'),
      // 골키퍼가 이번 판에 쓴 문맥 단계('k1', 'k3o' 등). 'rand'면 무작위로 뛴 판
      gk_lvl: plan.keeperLvl
    };
    var i;
    for (i = 0; i < this.names.length; i++) {
      var key = this.names[i].toLowerCase();
      row[key] = plan.preds[i][0];
      row[key + '_hit'] = plan.preds[i][0] === shot ? 1 : 0;
      row[key + '_lvl'] = plan.preds[i][1];
    }
    for (i = 0; i < this.predictors.length; i++) this.predictors[i].update(shot, goal);
    this.saves[this.q] += 1 - goal;
    this.played[this.q] += 1;
    this.t += 1;
    this.trial += 1;
    if (this.t >= this.n) {
      this.q += 1;
      this.t = 0;
    }
    this.plan = null;
    return row;
  };

  // 저장해 둔 슛 기록으로 진행 상태를 되살린다.
  function replay(seed, shots, options) {
    var engine = new Engine(seed, options);
    var rows = [];
    for (var i = 0; i < shots.length && !engine.finished(); i++) {
      engine.prepare();
      rows.push(engine.resolve(shots[i]));
    }
    return { engine: engine, rows: rows };
  }

  // ---------- 결과 코드 ----------

  var ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789';
  var LETTERS = ALPHABET.slice(0, 24);
  var CODE_VERSION = 1;          // 판 기록이 든 코드
  var CODE_VERSION_TOTAL = 2;    // 판 기록 없이 총 골 수만 든 코드
  var PID_LENGTH = 8;

  var CRC_TABLE = null;
  function crc32(bytes) {
    var i;
    if (!CRC_TABLE) {
      CRC_TABLE = [];
      for (i = 0; i < 256; i++) {
        var c = i;
        for (var k = 0; k < 8; k++) c = (c & 1) ? (0xEDB88320 ^ (c >>> 1)) : (c >>> 1);
        CRC_TABLE.push(c >>> 0);
      }
    }
    var crc = 0xFFFFFFFF;
    for (i = 0; i < bytes.length; i++) crc = CRC_TABLE[(crc ^ bytes[i]) & 0xFF] ^ (crc >>> 8);
    return (crc ^ 0xFFFFFFFF) >>> 0;
  }

  function isValidPid(pid) {
    if (typeof pid !== 'string' || pid.length !== PID_LENGTH || LETTERS.indexOf(pid.charAt(0)) < 0) return false;
    for (var i = 0; i < pid.length; i++) if (ALPHABET.indexOf(pid.charAt(i)) < 0) return false;
    return true;
  }

  function pidToBytes(pid) {
    var out = [];
    var acc = 0;
    var nbits = 0;
    for (var i = 0; i < pid.length; i++) {
      acc = (acc << 5) | ALPHABET.indexOf(pid.charAt(i));
      nbits += 5;
      if (nbits >= 8) {
        nbits -= 8;
        out.push((acc >>> nbits) & 0xFF);
        acc &= (1 << nbits) - 1;
      }
    }
    return out;
  }

  function packBits(bits) {
    var out = [];
    var i;
    for (i = 0; i < Math.floor((bits.length + 7) / 8); i++) out.push(0);
    for (i = 0; i < bits.length; i++) if (bits[i]) out[i >> 3] |= 0x80 >> (i & 7);
    return out;
  }

  function b32encode(bytes) {
    var chars = '';
    var acc = 0;
    var nbits = 0;
    for (var i = 0; i < bytes.length; i++) {
      acc = (acc << 8) | bytes[i];
      nbits += 8;
      while (nbits >= 5) {
        nbits -= 5;
        chars += ALPHABET.charAt((acc >>> nbits) & 31);
      }
      acc &= (1 << nbits) - 1;
    }
    if (nbits) chars += ALPHABET.charAt((acc << (5 - nbits)) & 31);
    return chars;
  }

  /* info: { completed, reconsent, changed, read(0~7), dev, includeData, goals }
     includeData가 false면 판 기록을 담지 않는다. 이때 goals(본 경기에서 넣은 골의 합계)를 주면 그 수만 담는다. */
  function encodeCode(pid, shots, keepers, nQuarters, nPerQuarter, info) {
    info = info || {};
    if (!isValidPid(pid)) throw new Error('bad pid');
    var includeData = info.includeData !== false;
    var total = nQuarters * nPerQuarter;
    var withTotal = !includeData && info.goals !== undefined && info.goals !== null;
    if (withTotal && !(info.goals >= 0 && info.goals <= total && Math.floor(info.goals) === info.goals)) throw new Error('bad goals');
    var read = info.read || 0;
    if (read < 0 || read > 7) throw new Error('bad read');
    var flags = 0;
    if (info.completed !== false) flags |= 1;
    if (info.reconsent !== false) flags |= 2;
    if (info.changed) flags |= 4;
    flags |= read << 3;
    if (info.dev) flags |= 64;
    if (includeData) {
      if (shots.length !== total || keepers.length !== total) throw new Error('bad length');
      flags |= 128;
    }
    var body = [withTotal ? CODE_VERSION_TOTAL : CODE_VERSION].concat(pidToBytes(pid), [flags, nQuarters, nPerQuarter]);
    if (includeData) body = body.concat(packBits(shots), packBits(keepers));
    else if (withTotal) body.push((info.goals >>> 8) & 0xFF, info.goals & 0xFF);
    var crc = crc32(body);
    body.push((crc >>> 24) & 0xFF, (crc >>> 16) & 0xFF, (crc >>> 8) & 0xFF, crc & 0xFF);
    return b32encode(body);
  }

  // ---------- 보상 ----------

  var REWARD_BASE = 5000;        // 끝까지 마친 사람의 참여 보상(원)
  var REWARD_PER_GOAL = 15;      // 본 경기에서 넣은 골 1개당(원). 연습은 세지 않는다

  function reward(scored) {
    var bonus = REWARD_PER_GOAL * scored;
    return { goals: scored, base: REWARD_BASE, bonus: bonus, total: REWARD_BASE + bonus };
  }

  function won(amount) {
    return String(amount).replace(/\B(?=(\d{3})+(?!\d))/g, ',') + '원';
  }

  // 예: 302골 → 5,000원 + 4,530원 = 9,530원
  function rewardText(scored) {
    var r = reward(scored);
    return scored + '골 → ' + won(r.base) + ' + ' + won(r.bonus) + ' = ' + won(r.total);
  }

  function randomPid() {
    var values = [];
    var i;
    var cryptoObj = (typeof crypto !== 'undefined' && crypto.getRandomValues) ? crypto : null;
    if (cryptoObj) {
      var buf = new Uint8Array(PID_LENGTH);
      cryptoObj.getRandomValues(buf);
      for (i = 0; i < PID_LENGTH; i++) values.push(buf[i]);
    } else {
      for (i = 0; i < PID_LENGTH; i++) values.push(Math.floor(Math.random() * 256));
    }
    var pid = LETTERS.charAt(Math.floor(values[0] * 24 / 256));
    for (i = 1; i < PID_LENGTH; i++) pid += ALPHABET.charAt(values[i] & 31);
    return pid;
  }

  return {
    N_QUARTERS: N_QUARTERS,
    PREDICTOR_WINDOW: PREDICTOR_WINDOW,
    KEEPER_MIN_CHI: KEEPER_MIN_CHI,
    TRIALS_PER_QUARTER: TRIALS_PER_QUARTER,
    BLOCK_SIZE: BLOCK_SIZE,
    PRACTICE_TRIALS: PRACTICE_TRIALS,
    Mulberry32: Mulberry32,
    fnv1a32: fnv1a32,
    subSeed: subSeed,
    ContextPredictor: ContextPredictor,
    makeSchedule: makeSchedule,
    practiceSchedule: practiceSchedule,
    Engine: Engine,
    replay: replay,
    crc32: crc32,
    isValidPid: isValidPid,
    encodeCode: encodeCode,
    REWARD_BASE: REWARD_BASE,
    REWARD_PER_GOAL: REWARD_PER_GOAL,
    reward: reward,
    won: won,
    rewardText: rewardText,
    randomPid: randomPid
  };
});
