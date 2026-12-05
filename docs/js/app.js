/* 화면 흐름과 입력 처리: 안내 → 연습 → 1~4쿼터 → 질문 → 설명 → 결과 */
(function () {
  'use strict';

  var Core = window.PKCore;
  var Store = window.PKStore;
  var Sync = window.PKSync;
  var CONFIG = window.PK_CONFIG || {};

  var FLIGHT_MS = 280;        // 공이 날아가고 골키퍼가 몸을 날리는 시간
  var HOLD_MS = 470;          // 골/선방을 보여 주는 시간. 끝나면 바로 다음 판을 찰 수 있다
  var GUARD_MS = 400;         // 버튼을 눌러 경기 화면에 들어온 직후에는 차기를 받지 않는다(버튼을 누르던 손가락이 슛이 되지 않게)
  var SWIPE_PART = 0.05;      // 옆으로 이만큼(경기 화면 너비의 5%, 16~36px) 밀면 그쪽으로 찬다
  var SWIPE_MIN = 16;
  var SWIPE_MAX = 36;
  var SWIPE_SLOPE = 0.2;      // 옆으로 민 거리가 위아래로 움직인 거리의 이 배보다 작으면(거의 위아래로만 밀면) 차지 않는다
  var REST_LOCK_MS = 2000;    // 쉬는 화면이 뜬 뒤 '계속'을 누를 수 있게 되기까지(연달아 누르던 손가락에 넘어가지 않게)
  var CHOICE_LOCK_MS = 3000;  // 설명 화면이 뜬 뒤 선택 버튼을 누를 수 있게 되기까지
  var CONFIRM_LOCK_MS = 1000; // 다시 묻는 버튼을 누를 수 있게 되기까지
  var CONSENT_WORD = '동의합니다';   // 안내 화면의 입력 칸에 직접 쳐야 시작 버튼이 눌린다(띄어쓰기와 끝의 마침표는 보지 않는다)
  var CONSENT_HINT = '입력하면 시작 버튼을 누를 수 있습니다.';
  var CONSENT_DONE = '확인했습니다. 버튼을 눌러 시작해 주세요.';
  var CONSENT_BLUR_MS = 600;  // 맞게 친 뒤 자판을 내리기까지(자판이 시작 버튼을 가리지 않게)
  var CONSENT_POLL_MS = 250;  // 입력 칸을 쓰는 동안 글자를 다시 읽는 간격(조합 중인 글자를 알려 주지 않는 자판에 대비)
  var KEYBOARD_MIN = 60;      // 화면이 이만큼(px) 넘게 가려지면 자판이 올라온 것으로 본다
  var DEV_TRIALS = 12;        // ?dev=1 일 때 쿼터당 판수
  var TEXT_LIMIT = 500;
  // 서버에 올리는 판 기록의 칸(이 순서대로 보낸다)
  var TRIAL_FIELDS = ['q', 't', 'trial', 'shot', 'keeper', 'goal', 'p1', 'p1_hit', 'p1_lvl', 'p2', 'p2_hit', 'p2_lvl',
                      'p3', 'p3_hit', 'p3_lvl', 'gk_mode', 'gk_plan', 'gk_lvl', 'decided_ms', 'shown_ms', 'touch_ms',
                      'rt_ms', 'away'];
  var SIDE_FIELDS = { shot: 1, keeper: 1, p1: 1, p2: 1, p3: 1 };   // 왼쪽 L, 오른쪽 R로 적는 칸
  var SCREENS = ['intro', 'resume', 'play', 'ready', 'rest', 'question', 'debrief', 'result'];

  var DEBRIEF = [
    '<h2>알려 드릴 것이 있어요</h2>',
    '<p>이 게임은 학습심리학 수업의 실습 과제였어요. 시작할 때 말씀드리지 않은 것이 하나 있어요.</p>',
    '<ul>',
    '<li>일부 쿼터에서 골키퍼(컴퓨터)는 그때까지 찬 방향에서 버릇(패턴)을 찾아, 다음에 찰 것 같은 쪽으로 미리 몸을 날렸어요.</li>',
    '<li>나머지 쿼터에서는 어느 쪽으로 차든 상관없이 정해진 비율로만 막았어요. 보상은 네 쿼터의 골을 모두 합쳐 계산해요.</li>',
    '<li>알아보려던 것은 “읽히지 않는 슛에만 골이 들어가면, 사람이 점점 읽히지 않게 차게 되는가”예요.</li>',
    '</ul>',
    '<p>미리 알면 차는 방식이 달라질 수 있어서 끝난 뒤에 말씀드려요. 너그럽게 이해해 주세요.</p>',
    '<p class="quiet">아직 참여하지 않은 친구에게는 게임 내용을 말하지 말아 주세요.</p>',
    '<p>기록에는 이름이 없고 수업 과제(보고서)에만 써요. 이 설명을 듣고도 내 기록을 과제에 써도 괜찮은지 다시 여쭤볼게요.</p>'
  ].join('');

  var QUESTIONS = [
    { title: '어떻게 찼나요?', sub: '어느 쪽으로 찰지 어떤 식으로 골랐는지 자유롭게 적어 주세요.' },
    { title: '골키퍼가 중간에 달라졌다고 느꼈나요?', sub: '' },
    { title: '골키퍼가 내 슛을 읽는다고 느꼈나요?', sub: '1(전혀 아니다)부터 7(매우 그렇다)까지에서 골라 주세요.' }
  ];

  // ---------- 주소 옵션(개발용) ----------

  function readQuery() {
    var out = {};
    var text = (window.location.search || '').replace(/^\?/, '');
    if (!text) return out;
    var parts = text.split('&');
    for (var i = 0; i < parts.length; i++) {
      var at = parts[i].indexOf('=');
      try {
        if (at < 0) out[decodeURIComponent(parts[i])] = '';
        else out[decodeURIComponent(parts[i].slice(0, at))] = decodeURIComponent(parts[i].slice(at + 1));
      } catch (e) { /* 읽을 수 없는 옵션은 무시 */ }
    }
    return out;
  }

  function clampInt(text, low, high, fallback) {
    var value = parseInt(text, 10);
    if (isNaN(value)) return fallback;
    return Math.max(low, Math.min(high, value));
  }

  var query = readQuery();
  var opt = {
    auto: (query.auto !== undefined && query.auto !== '0') ? (query.auto || '1') : '',
    startQ: clampInt(query.q, 1, Core.N_QUARTERS, 1),
    instant: query.speed === '0',
    decline: query.decline === '1',
    reset: query.reset === '1'
  };
  opt.dev = query.dev === '1' || !!opt.auto || opt.startQ > 1 || query.n !== undefined;
  opt.n = opt.dev
    ? clampInt(query.n, 4, Core.TRIALS_PER_QUARTER, query.dev === '1' ? DEV_TRIALS : Core.TRIALS_PER_QUARTER)
    : Core.TRIALS_PER_QUARTER;
  if (!opt.auto) opt.instant = false;

  // ---------- 상태 ----------

  var S = null;            // 이 기기에 적어 두는 세션 정보
  var engine = null;
  var rows = [];           // 본 경기의 판 기록
  var goals = [0, 0, 0, 0];
  var stage = null;
  var shownScreen = '';
  var mode = '';           // 'practice' | 'game'
  var practice = null;
  var phase = 'wait';      // wait: 입력을 받지 않음, ready: 차기를 기다림, anim: 움직이는 중
  var fingers = {};        // 경기 화면에 닿아 있는 손가락(마우스 포함): 번호 → { x0, y0, x, y, spent, line }
  var lineCount = 0;       // 손가락이 지나간 자리에 그리는 선의 번호(댈 때마다 새 선)
  var cur = null;          // 지금 판에 미리 정해 둔 것과 시각
  var awayFlag = false;    // 지난 판 뒤로 화면을 벗어났거나 멈춘 적이 있는가
  var consentOk = false;   // 안내 화면의 입력 칸에 맞게 쳤는가
  var consentBlur = 0;
  var consentPoll = 0;
  var paused = false;
  var rotated = false;
  var restQuarter = 0;
  var questionIndex = 0;
  var clockOffset = 0;
  var guardUntil = 0;
  var frameId = 0;
  var frameTimer = 0;
  var autoRng = null;
  var autoCount = 0;
  var wakeLock = null;
  var trapped = false;
  var el = {};

  function byId(id) {
    return document.getElementById(id);
  }

  var perf = (window.performance && typeof window.performance.now === 'function')
    ? function () { return window.performance.now(); }
    : function () { return Date.now(); };

  // 세션을 시작한 때부터 흐른 시간(ms). 새로고침해도 이어지게 시작 시각을 기준으로 잡는다.
  function syncClock() {
    clockOffset = Date.now() - S.startedAt - perf();
  }

  function nowMs() {
    return Math.round(perf() + clockOffset);
  }

  function eventMs(e) {
    var now = perf();
    var stamp = e && e.timeStamp;
    if (typeof stamp !== 'number' || stamp > now || now - stamp > 1000) stamp = now;
    return Math.round(stamp + clockOffset);
  }

  function requestFrame(fn) {
    if (window.requestAnimationFrame) return window.requestAnimationFrame(fn);
    return window.setTimeout(fn, 16);
  }

  function cancelFrame() {
    if (frameId) {
      if (window.cancelAnimationFrame) window.cancelAnimationFrame(frameId);
      else window.clearTimeout(frameId);
      frameId = 0;
    }
    if (frameTimer) {
      window.clearTimeout(frameTimer);
      frameTimer = 0;
    }
  }

  function save() {
    if (S) Store.saveSession(S);
  }

  function setPhase(next) {
    phase = next;
    el.play.setAttribute('data-phase', next);
  }

  // ---------- 서버에 올리기 ----------

  function isoTime(ms) {
    return ms ? new Date(ms).toISOString() : '';
  }

  // 세션 기록 한 줄(지금 상태 그대로)
  function sessionRecord() {
    var info = S.info || {};
    var answers = S.answers || {};
    var played = [0, 0, 0, 0];
    var i;
    for (i = 0; i < rows.length; i++) played[rows[i].q - 1] += 1;
    S.seq = (S.seq || 0) + 1;
    var record = {
      version: S.version || '', started_at: isoTime(S.startedAt), ended_at: isoTime(S.endedAt),
      completed: S.completed ? 1 : 0, reconsent: (S.reconsent === 0 || S.reconsent === 1) ? S.reconsent : '',
      q_how: answers.how || '', q_changed: answers.changed || '', q_changed_detail: answers.detail || '',
      q_read: answers.read || '',
      n_per_quarter: S.n, n_away: S.nAway || 0, resumed: S.resumed || 0,
      ua: info.ua || '', platform: info.platform || '', lang: info.lang || '',
      screen_w: info.screen_w || '', screen_h: info.screen_h || '', dpr: info.dpr || '', inapp: info.inapp || '',
      code: S.code || '', storage: info.storage === undefined ? '' : info.storage,
      replay_mismatch: S.replayMismatch || 0, seq: S.seq
    };
    for (i = 0; i < Core.N_QUARTERS; i++) {
      record['goals_q' + (i + 1)] = S.goals ? S.goals[i] : (played[i] === S.n ? goals[i] : '');
    }
    return record;
  }

  function trialRecords(q) {
    var out = [];
    for (var i = 0; i < rows.length; i++) {
      if (rows[i].q !== q) continue;
      var line = [];
      for (var c = 0; c < TRIAL_FIELDS.length; c++) {
        var value = rows[i][TRIAL_FIELDS[c]];
        line.push(SIDE_FIELDS[TRIAL_FIELDS[c]] ? 'LR'.charAt(value) : value);
      }
      out.push(line);
    }
    return out;
  }

  /* 올려야 하는데 아직 넘기지 않은 것을 보내는 쪽에 넘긴다: 끝난 쿼터의 판 기록, 다 끝났을 때의 세션 기록.
     무엇을 넘겼는지 적어 두므로 여러 번 불러도 되고, 끊겼다 이어 했을 때 빠진 것이 있으면 여기서 채워진다. */
  function sync() {
    if (!S || !Sync.on()) return;
    if (!S.up) S.up = {};
    var done = S.stage === 'done';
    var body;
    var changed = false;
    if (done && S.reconsent === 0) {
      // 기록을 빼 달라고 한 경우: 아직 안 보낸 것은 버리고, 이미 올라간 것을 지워 달라고 한다
      if (!S.up.end) {
        Sync.forget(S.pid);
        Sync.push({
          v: 1, pid: S.pid, dev: S.dev ? 1 : 0, kind: 'withdraw',
          session: { version: S.version || '', started_at: isoTime(S.startedAt), ended_at: isoTime(S.endedAt),
                     n_per_quarter: S.n, code: S.code || '' }
        });
        S.up.end = 1;
        changed = true;
      }
    } else {
      var played = [0, 0, 0, 0];
      for (var i = 0; i < rows.length; i++) played[rows[i].q - 1] += 1;
      for (var q = S.startQ; q <= Core.N_QUARTERS; q++) {
        if (played[q - 1] !== S.n || S.up['q' + q]) continue;
        body = { v: 1, pid: S.pid, dev: S.dev ? 1 : 0, kind: 'quarter' };
        body.trials = { q: q, cols: TRIAL_FIELDS, rows: trialRecords(q) };
        body.session = sessionRecord();
        Sync.push(body);
        S.up['q' + q] = 1;
        changed = true;
      }
      if (done && !S.up.end) {
        Sync.push({ v: 1, pid: S.pid, dev: S.dev ? 1 : 0, kind: 'finish', session: sessionRecord() });
        S.up.end = 1;
        changed = true;
      }
    }
    if (changed) save();
  }

  // 개발용: 결과 화면에 올리기 상태를 보여 준다.
  function renderSync(state) {
    if (!el.devSync || !S || !S.dev) return;
    var text;
    if (!state.on) text = '저장 주소 없음(이 기기에만 기록)';
    else if (state.pending) text = '저장: ' + state.pending + '건 대기 중' + (state.error ? ' · ' + state.error : '');
    else text = '저장: 모두 올라감(' + state.sent + '건)';
    el.devSync.textContent = text;
  }

  // ---------- 세션 ----------

  function deviceInfo() {
    var ua = navigator.userAgent || '';
    var marks = [['KAKAOTALK', 'kakaotalk'], ['NAVER', 'naver'], ['Instagram', 'instagram'], ['FBAN', 'facebook'],
                 ['FBAV', 'facebook'], ['Line/', 'line'], ['DaumApps', 'daum']];
    var inapp = '';
    for (var i = 0; i < marks.length; i++) {
      if (ua.indexOf(marks[i][0]) >= 0) {
        inapp = marks[i][1];
        break;
      }
    }
    var scr = window.screen || {};
    return {
      ua: ua, platform: navigator.platform || '', lang: navigator.language || '',
      screen_w: scr.width || 0, screen_h: scr.height || 0, dpr: window.devicePixelRatio || 1,
      inapp: inapp, storage: Store.persistent() ? 1 : 0
    };
  }

  function newSession() {
    Store.clearAll();
    S = {
      v: 1, pid: Core.randomPid(), dev: opt.dev ? 1 : 0, n: opt.n, startQ: opt.startQ,
      version: CONFIG.version || '', startedAt: Date.now(), endedAt: 0,
      stage: 'practice', qIndex: 0, resumed: 0, nAway: 0, replayMismatch: 0,
      answers: { how: '', changed: '', detail: '', read: 0 },
      reconsent: null, completed: 0, code: '', goals: null,
      info: deviceInfo()
    };
    syncClock();
    save();
  }

  function seedOf() {
    return Core.fnv1a32(S.pid);
  }

  function allQuartersQueued() {
    for (var q = S.startQ; q <= Core.N_QUARTERS; q++) {
      if (!S.up || !S.up['q' + q]) return false;
    }
    return true;
  }

  // 적어 둔 슛 기록으로 진행 상태를 되살린다.
  function restoreGame() {
    var entries = Store.loadTrials(S.startQ, Core.N_QUARTERS, S.n);
    var shots = [];
    var i;
    for (i = 0; i < entries.length; i++) shots.push(entries[i].shot);
    var back = Core.replay(seedOf(), shots, { nPerQuarter: S.n, startQuarter: S.startQ });
    engine = back.engine;
    rows = back.rows;
    goals = [0, 0, 0, 0];
    var mismatch = 0;
    for (i = 0; i < rows.length; i++) {
      var row = rows[i];
      var entry = entries[i];
      if (row.keeper !== entry.keeper) mismatch += 1;
      row.decided_ms = entry.decided_ms;
      row.shown_ms = entry.shown_ms;
      row.touch_ms = entry.touch_ms;
      row.rt_ms = entry.rt_ms;
      row.away = entry.away;
      goals[row.q - 1] += row.goal;
    }
    S.replayMismatch = mismatch;
  }

  // ---------- 화면 바꾸기 ----------

  function show(name) {
    for (var i = 0; i < SCREENS.length; i++) el.screens[SCREENS[i]].hidden = SCREENS[i] !== name;
    shownScreen = name;
    fingers = {};
    if (stage) stage.trailClear();
    if (name !== 'play') {
      setPhase('wait');
      var card = el.screens[name].querySelector('.card');
      if (card) card.scrollTop = 0;
    }
    var active = document.activeElement;
    if (active && active.blur && active !== document.body) active.blur();
    fitToKeyboard();
    window.scrollTo(0, 0);
  }

  function autoClick(button, delay) {
    if (!opt.auto) return;
    window.setTimeout(function () {
      if (button.disabled) autoClick(button, 100);
      else button.click();
    }, delay === undefined ? (opt.instant ? 0 : 350) : delay);
  }

  function unlockLater(button, ms) {
    button.disabled = true;
    window.setTimeout(function () {
      button.disabled = false;
    }, opt.instant ? 0 : ms);
  }

  // ---------- 안내 화면: 동의한다는 말을 직접 치기 ----------

  function consentTyped() {
    var text = String(el.consentInput.value || '');
    if (text.normalize) text = text.normalize('NFC');
    text = text.replace(/[\s\u00A0\u200B-\u200D\u3000\uFEFF]/g, '').replace(/[.\u3002\uFF0E]+$/, '');
    return text === CONSENT_WORD;
  }

  // 글자가 바뀔 때마다(조합 중에도) 본다. 맞으면 시작 버튼을 풀고 잠시 뒤 자판을 내린다.
  function checkConsent() {
    var ok = consentTyped();
    if (ok === consentOk) return;
    consentOk = ok;
    el.btnConsent.disabled = !ok;
    el.consentInput.className = ok ? 'typed ok' : 'typed';
    el.consentHint.textContent = ok ? CONSENT_DONE : CONSENT_HINT;
    window.clearTimeout(consentBlur);
    if (ok) {
      consentBlur = window.setTimeout(function () {
        if (consentOk && document.activeElement === el.consentInput) el.consentInput.blur();
      }, CONSENT_BLUR_MS);
    }
  }

  function consentSoon() {
    checkConsent();
    window.setTimeout(checkConsent, 0);
  }

  // 자판이 화면 아래쪽을 가리기만 하는 브라우저(화면 틀은 그대로)에서도 입력 칸과 시작 버튼이 보이게,
  // 입력 칸을 쓰는 동안에는 앱을 보이는 영역에 맞춘다. 자판이 올라올 때 화면 틀이 줄어드는 브라우저에서는 할 일이 없다.
  function fitToKeyboard() {
    var view = window.visualViewport;
    var typing = shownScreen === 'intro' && document.activeElement === el.consentInput;
    var full = document.documentElement.clientHeight || window.innerHeight;
    if (typing && view && full - view.height > KEYBOARD_MIN) {
      el.app.style.top = Math.round(view.offsetTop) + 'px';
      el.app.style.bottom = 'auto';
      el.app.style.height = Math.round(view.height) + 'px';
    } else if (el.app.style.height) {
      el.app.style.top = '';
      el.app.style.bottom = '';
      el.app.style.height = '';
    }
  }

  function consentFocus(on) {
    window.clearInterval(consentPoll);
    if (on) {
      consentPoll = window.setInterval(checkConsent, CONSENT_POLL_MS);
      el.screens.intro.className = 'screen text typing';
      fitToKeyboard();
    } else {
      checkConsent();
      // 버튼을 누르는 중에 자리가 바뀌지 않게 조금 뒤에 되돌린다
      window.setTimeout(function () {
        if (document.activeElement !== el.consentInput) el.screens.intro.className = 'screen text';
        fitToKeyboard();
      }, 80);
    }
  }

  function showIntro() {
    show('intro');
    if (opt.auto) {
      el.consentInput.value = CONSENT_WORD;
      checkConsent();
    }
    autoClick(el.btnConsent);
  }

  function showReady() {
    el.readyTitle.textContent = '연습 끝!';
    el.readyText.textContent = '이제 진짜 경기를 시작해요. 골을 최대한 많이 넣어 보세요.';
    el.btnStart.textContent = S.startQ + '쿼터 시작';
    show('ready');
    unlockLater(el.btnStart, REST_LOCK_MS);
    autoClick(el.btnStart);
  }

  function showRest(q) {
    restQuarter = q;
    el.restTitle.textContent = q + '쿼터 끝!';
    el.restGoals.textContent = S.n + '번 중 ' + goals[q - 1] + '골';
    el.restText.textContent = q < Core.N_QUARTERS
      ? '잠깐 쉬어도 좋아요. 준비되면 계속을 눌러 주세요.'
      : '경기가 모두 끝났어요. 마지막으로 짧은 질문 세 개에 답해 주세요.';
    show('rest');
    unlockLater(el.btnContinue, REST_LOCK_MS);
    autoClick(el.btnContinue);
  }

  // ---------- 위쪽 표시줄 ----------

  // 오른쪽 위: 이번 쿼터에 넣은 골 / 찬 횟수. 쿼터마다 0에서 다시 센다.
  function tally(scored, kicks) {
    return '골 ' + scored + ' / ' + kicks;
  }

  function renderHud(q, done) {
    var i;
    if (mode === 'practice') {
      el.hudQuarter.textContent = '연습';
      el.hudGoals.textContent = tally(practice.goals, practice.i);
      el.bar.className = 'bar off';
      return;
    }
    el.hudQuarter.textContent = q + '쿼터';
    el.hudGoals.textContent = tally(goals[q - 1], done);
    el.bar.className = 'bar';
    for (i = 0; i < el.barFill.length; i++) {
      var share = i + 1 < q ? 1 : (i + 1 === q ? done / S.n : 0);
      el.barFill[i].style.width = Math.round(share * 1000) / 10 + '%';
    }
  }

  // ---------- 한 판 ----------

  function startPractice() {
    S.stage = 'practice';
    save();
    mode = 'practice';
    practice = { plan: Core.practiceSchedule(seedOf()), i: 0, goals: 0 };
    show('play');
    el.tip.hidden = false;
    stage.layout();
    renderHud();
    guard();
    nextTrial();
  }

  function enterPlay() {
    mode = 'game';
    if (!engine) engine = new Core.Engine(seedOf(), { nPerQuarter: S.n, startQuarter: S.startQ });
    show('play');
    stage.layout();
    el.tip.hidden = true;
    guard();
    nextTrial();
  }

  // 골키퍼가 어떻게 할지는 여기서(차기 전에) 정해 두고, 찬 뒤에는 바꾸지 않는다.
  function nextTrial() {
    if (mode === 'practice') {
      cur = { save: practice.plan[practice.i], decided: nowMs(), shown: 0 };
    } else {
      var plan = engine.prepare();
      cur = { plan: plan, decided: nowMs(), shown: 0 };
      renderHud(plan.q, plan.t - 1);
    }
    stage.reset();
    arm();
  }

  function guard() {
    guardUntil = perf() + GUARD_MS;
  }

  // 처음 모습이 화면에 그려진 다음부터 차기를 받는다.
  function arm() {
    if (shownScreen !== 'play' || !cur) return;
    setPhase('wait');
    cancelFrame();
    if (paused || rotated) return;
    if (opt.instant) {
      armed();
      return;
    }
    var wait = guardUntil - perf();
    if (wait > 0) {
      frameTimer = window.setTimeout(function () {
        frameTimer = 0;
        arm();
      }, wait);
      return;
    }
    frameId = requestFrame(armed);
  }

  function armed() {
    frameId = 0;
    if (paused || rotated || shownScreen !== 'play' || !cur) return;
    cur.shown = nowMs();
    setPhase('ready');
    rebase();
    if (opt.auto) autoKick();
  }

  function kick(shot, touchMs) {
    if (phase !== 'ready' || !cur) return;
    var row;
    if (mode === 'practice') {
      row = { shot: shot, keeper: cur.save ? shot : 1 - shot, goal: cur.save ? 0 : 1 };
      practice.i += 1;
      practice.goals += row.goal;
    } else {
      row = engine.resolve(shot);
      row.decided_ms = cur.decided;
      row.shown_ms = cur.shown;
      row.touch_ms = Math.max(touchMs, cur.shown);
      row.rt_ms = row.touch_ms - row.shown_ms;
      row.away = awayFlag ? 1 : 0;
      awayFlag = false;
      rows.push(row);
      goals[row.q - 1] += row.goal;
      Store.appendTrial(row.q, row);
    }
    cur = null;
    setPhase('anim');
    if (opt.instant) {
      showOutcome(row);
      window.setTimeout(function () {
        afterTrial(row);
      }, 0);
      return;
    }
    animate(row);
  }

  function showOutcome(row) {
    stage.showResult(row.goal);
    if (mode === 'practice') renderHud();
    else renderHud(row.q, row.t);
  }

  function animate(row) {
    var start = perf();
    var shown = false;
    var finished = false;

    function finish() {
      if (finished) return;
      finished = true;
      cancelFrame();
      if (!shown) showOutcome(row);
      afterTrial(row);
    }

    function step() {
      frameId = 0;
      if (finished) return;
      var elapsed = perf() - start;
      if (elapsed >= FLIGHT_MS + HOLD_MS) {
        finish();
        return;
      }
      if (elapsed >= FLIGHT_MS) {
        if (!shown) {
          shown = true;
          showOutcome(row);
        }
        stage.pose(row.shot, row.keeper, row.goal, 1, (elapsed - FLIGHT_MS) / HOLD_MS);
      } else {
        stage.pose(row.shot, row.keeper, row.goal, elapsed / FLIGHT_MS, 0);
      }
      frameId = requestFrame(step);
    }

    cancelFrame();
    stage.pose(row.shot, row.keeper, row.goal, 0, 0);
    frameId = requestFrame(step);
    // 화면 갱신이 멈춘 경우에도 판이 끝나게 한다
    frameTimer = window.setTimeout(finish, FLIGHT_MS + HOLD_MS + 400);
  }

  function afterTrial(row) {
    if (mode === 'practice') {
      if (practice.i >= practice.plan.length) {
        S.stage = 'play';
        save();
        showReady();
        return;
      }
      nextTrial();
      return;
    }
    if (row.t >= S.n) {
      save();
      sync();
      showRest(row.q);
      return;
    }
    nextTrial();
  }

  // ---------- 밀어서 차기 ----------
  // 손가락을 대고 왼쪽이나 오른쪽으로 밀면 그쪽으로 찬다. 어디에 댔는지는 보지 않고 민 방향만 본다.
  // 한 번 찬 손가락은 뗐다가 다시 대야 또 찰 수 있다.

  function swipeNeed() {
    var width = el.play.clientWidth || 360;
    return Math.max(SWIPE_MIN, Math.min(SWIPE_MAX, SWIPE_PART * width));
  }

  function fingerDown(id, x, y) {
    lineCount += 1;
    fingers[id] = { x0: x, y0: y, x: x, y: y, spent: false, line: lineCount };
    if (stage && !paused && !rotated) stage.trailPoint(lineCount, x, y);
  }

  function fingerMove(id, x, y, e) {
    var f = fingers[id];
    if (!f) return;
    if (x === f.x && y === f.y) return;
    f.x = x;
    f.y = y;
    if (stage && !paused && !rotated) stage.trailPoint(f.line, x, y);
    if (f.spent || phase !== 'ready') return;
    var dx = x - f.x0;
    var dy = y - f.y0;
    if (Math.abs(dx) < swipeNeed() || Math.abs(dx) < SWIPE_SLOPE * Math.abs(dy)) return;
    f.spent = true;
    kick(dx < 0 ? 0 : 1, eventMs(e));
  }

  function fingerUp(id) {
    var f = fingers[id];
    if (!f) return;
    delete fingers[id];
    // 밀지 않고 뗐으면(그냥 누르기, 위아래로만 밀기) 미는 방향을 알려 준다
    if (!f.spent && phase === 'ready' && stage) stage.nudge();
  }

  // 찰 수 있게 된 순간에 닿아 있던 손가락은 그 자리에서부터 민 거리를 잰다(그 전에 움직인 것은 치지 않는다).
  function rebase() {
    for (var id in fingers) {
      if (Object.prototype.hasOwnProperty.call(fingers, id) && !fingers[id].spent) {
        fingers[id].x0 = fingers[id].x;
        fingers[id].y0 = fingers[id].y;
      }
    }
  }

  function onPointer(e) {
    if (shownScreen !== 'play') return;
    var id = 'p' + e.pointerId;
    if (e.type === 'pointerdown') {
      if (e.cancelable) e.preventDefault();
      if (e.button) return;
      if (e.pointerType === 'mouse' && el.play.setPointerCapture) {
        try {
          el.play.setPointerCapture(e.pointerId);
        } catch (err) { /* 무시 */ }
      }
      fingerDown(id, e.clientX, e.clientY);
    } else if (e.type === 'pointermove') {
      fingerMove(id, e.clientX, e.clientY, e);
    } else if (e.type === 'pointerup') {
      fingerMove(id, e.clientX, e.clientY, e);
      fingerUp(id);
    } else {
      delete fingers[id];
    }
  }

  // 예전 브라우저(포인터 이벤트 없음)
  function onTouch(e) {
    if (shownScreen !== 'play') return;
    if (e.type === 'touchstart' && e.cancelable) e.preventDefault();
    var list = e.changedTouches || [];
    for (var i = 0; i < list.length; i++) {
      var id = 't' + list[i].identifier;
      if (e.type === 'touchstart') {
        fingerDown(id, list[i].clientX, list[i].clientY);
      } else if (e.type === 'touchmove') {
        fingerMove(id, list[i].clientX, list[i].clientY, e);
      } else if (e.type === 'touchend') {
        fingerMove(id, list[i].clientX, list[i].clientY, e);
        fingerUp(id);
      } else {
        delete fingers[id];
      }
    }
  }

  function onMouse(e) {
    if (shownScreen !== 'play') return;
    if (e.type === 'mousedown') {
      if (e.cancelable) e.preventDefault();
      if (!e.button) fingerDown('m', e.clientX, e.clientY);
    } else if (e.type === 'mousemove') {
      fingerMove('m', e.clientX, e.clientY, e);
    } else {
      fingerMove('m', e.clientX, e.clientY, e);
      fingerUp('m');
    }
  }

  function onKey(e) {
    if (shownScreen !== 'play') return;
    var key = e.key || '';
    if (key === 'ArrowLeft' || key === 'Left') kick(0, eventMs(e));
    else if (key === 'ArrowRight' || key === 'Right') kick(1, eventMs(e));
  }

  // ---------- 멈춤: 화면을 벗어났을 때, 가로로 돌렸을 때 ----------

  function leave() {
    if (shownScreen !== 'play' || paused) return;
    paused = true;
    fingers = {};
    if (stage) stage.trailClear();
    if (mode === 'game') {
      awayFlag = true;
      S.nAway = (S.nAway || 0) + 1;
      save();
    }
    if (phase === 'ready') setPhase('wait');
    el.pause.hidden = false;
    autoClick(el.btnUnpause);
  }

  function unpause() {
    paused = false;
    el.pause.hidden = true;
    wake();
    guard();
    if (shownScreen === 'play' && phase === 'wait' && cur) arm();
  }

  function isLandscape() {
    // 손가락으로 쓰는 기기(폰, 태블릿)에서만 본다
    var coarse = window.matchMedia ? window.matchMedia('(pointer: coarse)').matches : ('ontouchstart' in window);
    if (!coarse) return false;
    var so = window.screen && window.screen.orientation && window.screen.orientation.type;
    if (so) return so.indexOf('landscape') === 0;
    if (typeof window.orientation === 'number') return Math.abs(window.orientation) === 90;
    return false;
  }

  function checkRotation() {
    var now = isLandscape();
    if (now !== rotated) {
      rotated = now;
      el.rotate.hidden = !now;
      if (now) {
        if (shownScreen === 'play') {
          if (mode === 'game') awayFlag = true;
          if (phase === 'ready') setPhase('wait');
        }
      }
    }
    if (shownScreen === 'play' && stage) {
      stage.layout();
      if (!rotated && !paused && phase === 'wait' && cur) arm();
    }
  }

  function onResize() {
    checkRotation();
    window.setTimeout(checkRotation, 350);
  }

  function wake() {
    try {
      if (!navigator.wakeLock || !navigator.wakeLock.request || document.hidden) return;
      navigator.wakeLock.request('screen').then(function (lock) {
        wakeLock = lock;
      }, function () { /* 지원하지 않거나 거절됨 */ });
    } catch (e) { /* 무시 */ }
  }

  // 뒤로 가기를 한 번 눌러도 바로 나가지 않게 한다.
  function trapBack() {
    if (trapped) return;
    try {
      window.history.pushState({ pk: 1 }, document.title);
      trapped = true;
    } catch (e) { /* 무시 */ }
  }

  function onPopState() {
    if (!S || S.stage === 'done' || !trapped) return;
    try {
      window.history.pushState({ pk: 1 }, document.title);
    } catch (e) { /* 무시 */ }
    leave();
  }

  // ---------- 질문 ----------

  function makePick(text, value) {
    var b = document.createElement('button');
    b.type = 'button';
    b.className = 'pick';
    b.textContent = text;
    b.setAttribute('data-value', value);
    return b;
  }

  function choose(group, button) {
    var items = group.querySelectorAll('.pick');
    for (var i = 0; i < items.length; i++) items[i].className = items[i] === button ? 'pick on' : 'pick';
  }

  function showQuestion(index) {
    questionIndex = index;
    S.stage = 'questions';
    S.qIndex = index;
    save();
    var info = QUESTIONS[index];
    el.qStep.textContent = '질문 ' + (index + 1) + ' / ' + QUESTIONS.length;
    el.qTitle.textContent = info.title;
    el.qBody.innerHTML = '';
    el.btnNext.disabled = true;
    var sub;
    if (info.sub) {
      sub = document.createElement('p');
      sub.className = 'sub';
      sub.style.marginTop = '0';
      sub.textContent = info.sub;
      el.qBody.appendChild(sub);
    }
    if (index === 0) {
      var area = document.createElement('textarea');
      area.id = 'q-how';
      area.maxLength = TEXT_LIMIT;
      area.placeholder = '여기에 적어 주세요';
      area.value = S.answers.how || '';
      area.oninput = function () {
        el.btnNext.disabled = !area.value.replace(/\s/g, '');
      };
      area.onkeyup = area.oninput;
      area.onchange = area.oninput;
      area.addEventListener('compositionend', area.oninput, false);
      el.qBody.appendChild(area);
      area.oninput();
    } else if (index === 1) {
      var group = document.createElement('div');
      group.className = 'choices';
      var yes = makePick('예', '예');
      var no = makePick('아니오', '아니오');
      group.appendChild(yes);
      group.appendChild(no);
      el.qBody.appendChild(group);
      var more = document.createElement('div');
      more.hidden = true;
      var moreLabel = document.createElement('p');
      moreLabel.className = 'sub';
      moreLabel.textContent = '언제, 어떻게 달라졌나요? (적지 않아도 돼요)';
      var detail = document.createElement('textarea');
      detail.id = 'q-detail';
      detail.maxLength = TEXT_LIMIT;
      detail.placeholder = '여기에 적어 주세요';
      detail.value = S.answers.detail || '';
      more.appendChild(moreLabel);
      more.appendChild(detail);
      el.qBody.appendChild(more);
      var pickChanged = function (button) {
        choose(group, button);
        group.setAttribute('data-value', button.getAttribute('data-value'));
        more.hidden = button !== yes;
        el.btnNext.disabled = false;
      };
      yes.onclick = function () { pickChanged(yes); };
      no.onclick = function () { pickChanged(no); };
      if (S.answers.changed === '예') pickChanged(yes);
      else if (S.answers.changed === '아니오') pickChanged(no);
    } else {
      var scale = document.createElement('div');
      scale.className = 'choices scale';
      var makeHandler = function (button) {
        return function () {
          choose(scale, button);
          scale.setAttribute('data-value', button.getAttribute('data-value'));
          el.btnNext.disabled = false;
        };
      };
      for (var v = 1; v <= 7; v++) {
        var b = makePick(String(v), String(v));
        b.onclick = makeHandler(b);
        scale.appendChild(b);
        if (S.answers.read === v) b.onclick();
      }
      el.qBody.appendChild(scale);
      var ends = document.createElement('div');
      ends.className = 'ends';
      ends.innerHTML = '<span>전혀 아니다</span><span>매우 그렇다</span>';
      el.qBody.appendChild(ends);
    }
    show('question');
    if (opt.auto) autoAnswer(index);
  }

  function readAnswer() {
    var node;
    if (questionIndex === 0) {
      S.answers.how = byId('q-how').value.replace(/^\s+|\s+$/g, '').slice(0, TEXT_LIMIT);
      return !!S.answers.how;
    }
    if (questionIndex === 1) {
      node = el.qBody.querySelector('.choices');
      S.answers.changed = node.getAttribute('data-value') || '';
      S.answers.detail = S.answers.changed === '예' ? byId('q-detail').value.replace(/^\s+|\s+$/g, '').slice(0, TEXT_LIMIT) : '';
      return !!S.answers.changed;
    }
    node = el.qBody.querySelector('.choices');
    S.answers.read = parseInt(node.getAttribute('data-value'), 10) || 0;
    return S.answers.read >= 1 && S.answers.read <= 7;
  }

  function nextQuestion() {
    if (!readAnswer()) return;
    if (questionIndex + 1 < QUESTIONS.length) {
      showQuestion(questionIndex + 1);
      return;
    }
    showDebrief();
  }

  function showDebrief() {
    S.stage = 'debrief';
    save();
    el.debriefBody.innerHTML = DEBRIEF;
    askDecline(false);
    show('debrief');
    unlockLater(el.btnAgree, CHOICE_LOCK_MS);
    unlockLater(el.btnDecline, CHOICE_LOCK_MS);
    autoClick(opt.decline ? el.btnDecline : el.btnAgree);
  }

  // 기록을 빼 달라고 하면 되돌릴 수 없으므로 한 번 더 묻는다.
  function askDecline(on) {
    el.debriefChoose.hidden = on;
    el.debriefConfirm.hidden = !on;
    if (on) {
      unlockLater(el.btnDeclineYes, CONFIRM_LOCK_MS);
      autoClick(el.btnDeclineYes);
    }
  }

  // ---------- 끝 ----------

  function finish(agree) {
    if (S.stage !== 'debrief') return;
    var shownGoals = goals.slice();
    var whole = S.startQ === 1 && rows.length === Core.N_QUARTERS * S.n;
    var scored = 0;
    for (var g = 0; g < shownGoals.length; g++) scored += shownGoals[g];
    S.total = scored;         // 본 경기에서 넣은 골의 합계(보상 계산용). 기록을 빼도 이것만은 남긴다
    S.reconsent = agree ? 1 : 0;
    S.completed = 1;
    S.endedAt = Date.now();
    if (agree) {
      var shots = [];
      var keepers = [];
      for (var i = 0; i < rows.length; i++) {
        shots.push(rows[i].shot);
        keepers.push(rows[i].keeper);
      }
      S.code = whole ? Core.encodeCode(S.pid, shots, keepers, Core.N_QUARTERS, S.n, {
        completed: true, reconsent: true, changed: S.answers.changed === '예', read: S.answers.read, dev: !!S.dev
      }) : '';
      S.goals = shownGoals;
    } else {
      // 쓰지 말라고 한 기록은 이 기기에서도 지우고, 참여를 마쳤다는 것과 총 골 수(보상 계산용)만 담은 코드를 만든다
      S.code = Core.encodeCode(S.pid, [], [], Core.N_QUARTERS, S.n, {
        completed: true, reconsent: false, changed: false, read: 0, dev: !!S.dev, includeData: false, goals: scored
      });
      S.answers = { how: '', changed: '', detail: '', read: 0 };
      S.goals = null;
      S.info = null;
      Store.clearTrials();
      rows = [];
    }
    S.stage = 'done';
    save();
    sync();
    showResult(false, shownGoals);
  }

  function showResult(revisit, shownGoals) {
    var list = shownGoals || S.goals;
    var note = '';
    el.resultTitle.textContent = revisit ? '이미 참여를 마쳤어요' : '끝났어요. 수고하셨어요!';
    if (S.reconsent === 0) note = '기록은 과제에 쓰지 않고 지웠어요(보상 계산을 위해 총 골 수만 남겼어요). 아래 코드를 보내 주시면 보상은 똑같이 드려요.';
    else if (revisit) note = '한 번만 참여할 수 있어요. 결과 코드는 아래에 있어요.';
    el.resultNote.textContent = note;
    el.resultNote.hidden = !note;
    if (list) {
      var html = '';
      var total = 0;
      for (var q = S.startQ; q <= Core.N_QUARTERS; q++) {
        html += '<div><span>' + q + '쿼터</span><strong>' + list[q - 1] + '</strong></div>';
        total += list[q - 1];
      }
      html += '<div><span>합계</span><strong>' + total + '</strong></div>';
      el.resultGoals.innerHTML = html;
    }
    el.resultGoals.hidden = !list;
    // 받을 보상: 총 골 수 → 참여 보상 + 골 보상 = 합계 (코드가 있을 때만)
    var paid = !!S.code && typeof S.total === 'number';
    if (paid) {
      var r = Core.reward(S.total);
      el.resultReward.innerHTML = '<span>' + S.total + '골 → ' + Core.won(r.base) + ' + ' + Core.won(r.bonus) + '</span> <strong>= ' +
        Core.won(r.total) + '</strong>';
    }
    el.resultReward.hidden = !paid;
    el.rewardCaption.hidden = !paid;
    el.resultCode.textContent = S.code || '(일부 쿼터만 진행해서 코드가 없어요)';
    el.btnCopy.disabled = !S.code;
    el.copyMsg.textContent = '';
    el.devReset.hidden = !S.dev;
    renderSync(Sync.status());
    show('result');
  }

  function legacyCopy(text) {
    var ok = false;
    var area = document.createElement('textarea');
    area.value = text;
    area.setAttribute('readonly', '');
    area.style.position = 'fixed';
    area.style.top = '0';
    area.style.left = '0';
    area.style.opacity = '0';
    document.body.appendChild(area);
    try {
      area.focus();
      area.select();
      area.setSelectionRange(0, text.length);
      ok = document.execCommand('copy');
    } catch (e) {
      ok = false;
    }
    document.body.removeChild(area);
    return ok;
  }

  function copyCode() {
    var text = S.code;
    if (!text) return;
    var done = function (ok) {
      el.copyMsg.textContent = ok
        ? '복사했어요. 카톡 대화창에 붙여 넣어 보내 주세요.'
        : '복사가 안 되면 위의 코드를 길게 눌러 전체를 선택한 뒤 복사해 주세요.';
    };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(function () {
        done(true);
      }, function () {
        done(legacyCopy(text));
      });
    } else {
      done(legacyCopy(text));
    }
  }

  // ---------- 자동 진행(개발용) ----------

  function autoChoice() {
    var last = rows.length ? rows[rows.length - 1] : null;
    if (!autoRng) autoRng = new Core.Mulberry32(Core.fnv1a32(S.pid + 'auto'));
    autoCount += 1;
    if (opt.auto === 'left') return 0;
    if (opt.auto === 'llrr') return ((autoCount - 1) >> 1) & 1;
    if (opt.auto === 'alt' && last) return autoRng.below(100) < 70 ? 1 - last.shot : last.shot;
    if (opt.auto === 'wsls' && last) return last.goal ? last.shot : 1 - last.shot;
    return autoRng.bit();
  }

  function autoKick() {
    window.setTimeout(function () {
      if (phase === 'ready') kick(autoChoice(), nowMs());
    }, opt.instant ? 0 : 160);
  }

  function autoAnswer(index) {
    window.setTimeout(function () {
      if (index === 0) {
        var area = byId('q-how');
        area.value = '(자동 진행)';
        area.oninput();
      } else if (index === 1) {
        el.qBody.querySelectorAll('.pick')[1].onclick();
      } else {
        el.qBody.querySelectorAll('.pick')[3].onclick();
      }
      autoClick(el.btnNext, 0);
    }, opt.instant ? 0 : 250);
  }

  // ---------- 시작 ----------

  function begin() {
    wake();
    trapBack();
    newSession();
    startPractice();
  }

  function resume() {
    S.resumed = (S.resumed || 0) + 1;
    syncClock();
    wake();
    trapBack();
    if (S.stage === 'practice') {
      save();
      startPractice();
      return;
    }
    restoreGame();
    save();
    sync();
    if (S.stage === 'play') {
      awayFlag = true;    // 끊겼다 이어 한 첫 판에도 화면 이탈 표시를 남긴다
      if (engine.finished()) showRest(Core.N_QUARTERS);
      else if (rows.length === 0) showReady();
      else if (engine.t === 0) showRest(engine.q - 1);
      else enterPlay();
      return;
    }
    if (S.stage === 'questions') {
      showQuestion(Math.min(S.qIndex || 0, QUESTIONS.length - 1));
      return;
    }
    showDebrief();
  }

  function bind() {
    el.screens = {};
    for (var i = 0; i < SCREENS.length; i++) el.screens[SCREENS[i]] = byId('screen-' + SCREENS[i]);
    el.play = el.screens.play;
    el.hudQuarter = byId('hud-quarter');
    el.hudGoals = byId('hud-goals');
    el.bar = byId('hud-bar');
    el.barFill = el.bar.querySelectorAll('b');
    el.tip = byId('practice-tip');
    el.devBadge = byId('dev-badge');
    el.app = byId('app');
    el.btnConsent = byId('btn-consent');
    el.consentInput = byId('consent-input');
    el.consentHint = byId('consent-hint');
    el.btnResume = byId('btn-resume');
    el.readyTitle = byId('ready-title');
    el.readyText = byId('ready-text');
    el.btnStart = byId('btn-start');
    el.restTitle = byId('rest-title');
    el.restGoals = byId('rest-goals');
    el.restText = byId('rest-text');
    el.btnContinue = byId('btn-continue');
    el.qStep = byId('q-step');
    el.qTitle = byId('q-title');
    el.qBody = byId('q-body');
    el.btnNext = byId('btn-next');
    el.debriefBody = byId('debrief-body');
    el.debriefChoose = byId('debrief-choose');
    el.debriefConfirm = byId('debrief-confirm');
    el.btnAgree = byId('btn-agree');
    el.btnDecline = byId('btn-decline');
    el.btnDeclineYes = byId('btn-decline-yes');
    el.btnDeclineNo = byId('btn-decline-no');
    el.resultTitle = byId('result-title');
    el.resultNote = byId('result-note');
    el.resultGoals = byId('result-goals');
    el.resultReward = byId('result-reward');
    el.rewardCaption = byId('reward-caption');
    el.resultCode = byId('result-code');
    el.btnCopy = byId('btn-copy');
    el.copyMsg = byId('copy-msg');
    el.devReset = byId('dev-reset');
    el.devSync = byId('dev-sync');
    el.pause = byId('overlay-pause');
    el.btnUnpause = byId('btn-unpause');
    el.rotate = byId('overlay-rotate');

    el.btnConsent.onclick = function () {
      checkConsent();
      if (!consentOk) return;
      el.btnConsent.disabled = true;
      begin();
    };
    var typedEvents = ['input', 'change', 'keyup', 'paste', 'compositionstart', 'compositionupdate', 'compositionend'];
    for (var t = 0; t < typedEvents.length; t++) el.consentInput.addEventListener(typedEvents[t], consentSoon, false);
    el.consentInput.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' || e.keyCode === 13) {      // 자판의 완료(엔터)를 누르면 자판을 내린다
        e.preventDefault();
        consentSoon();
        el.consentInput.blur();
      }
    }, false);
    el.consentInput.addEventListener('focus', function () { consentFocus(true); }, false);
    el.consentInput.addEventListener('blur', function () { consentFocus(false); }, false);
    if (window.visualViewport && window.visualViewport.addEventListener) {
      window.visualViewport.addEventListener('resize', fitToKeyboard, false);
      window.visualViewport.addEventListener('scroll', fitToKeyboard, false);
    }
    el.btnResume.onclick = function () {
      el.btnResume.disabled = true;
      resume();
    };
    el.btnStart.onclick = function () {
      wake();
      enterPlay();
    };
    el.btnContinue.onclick = function () {
      wake();
      if (restQuarter < Core.N_QUARTERS) enterPlay();
      else showQuestion(0);
    };
    el.btnNext.onclick = nextQuestion;
    el.btnAgree.onclick = function () { finish(true); };
    el.btnDecline.onclick = function () { askDecline(true); };
    el.btnDeclineYes.onclick = function () { finish(false); };
    el.btnDeclineNo.onclick = function () { askDecline(false); };
    el.btnCopy.onclick = copyCode;
    el.btnUnpause.onclick = unpause;
    byId('link-reset').onclick = function (e) {
      e.preventDefault();
      if (!S || !S.dev) return;
      Store.clearAll();
      Sync.clear();
      window.location.reload();
    };

    if (window.PointerEvent) {
      el.play.addEventListener('pointerdown', onPointer, { passive: false });
      el.play.addEventListener('pointermove', onPointer, false);
      el.play.addEventListener('pointerup', onPointer, false);
      el.play.addEventListener('pointercancel', onPointer, false);
    } else {
      el.play.addEventListener('touchstart', onTouch, { passive: false });
      el.play.addEventListener('touchmove', onTouch, false);
      el.play.addEventListener('touchend', onTouch, false);
      el.play.addEventListener('touchcancel', onTouch, false);
      el.play.addEventListener('mousedown', onMouse, false);
      document.addEventListener('mousemove', onMouse, false);
      document.addEventListener('mouseup', onMouse, false);
    }
    document.addEventListener('keydown', onKey, false);
    document.addEventListener('touchmove', function (e) {
      if (shownScreen === 'play' && e.cancelable) e.preventDefault();
    }, { passive: false });
    document.addEventListener('gesturestart', function (e) { e.preventDefault(); }, false);
    // 글 상자 밖을 누르면 자판을 내린다
    document.addEventListener('touchend', function (e) {
      var active = document.activeElement;
      if (active && (active.tagName === 'TEXTAREA' || active.tagName === 'INPUT') && e.target !== active) active.blur();
    }, false);
    // 자판이 내려간 뒤 화면이 밀려 올라간 채로 남지 않게 한다
    document.addEventListener('focusout', function () {
      window.setTimeout(function () {
        window.scrollTo(0, 0);
      }, 80);
    }, false);
    document.addEventListener('dblclick', function (e) { e.preventDefault(); }, false);
    document.addEventListener('contextmenu', function (e) {
      if (shownScreen === 'play') e.preventDefault();
    }, false);
    document.addEventListener('visibilitychange', function () {
      if (document.hidden) {
        leave();
        Sync.lastChance();
      } else {
        wake();
        Sync.wake();
      }
    }, false);
    window.addEventListener('blur', leave, false);
    window.addEventListener('pagehide', function () {
      leave();
      Sync.lastChance();
    }, false);
    window.addEventListener('online', function () {
      Sync.wake();
    }, false);
    window.addEventListener('popstate', onPopState, false);
    window.addEventListener('resize', onResize, false);
    window.addEventListener('orientationchange', onResize, false);
  }

  function boot() {
    Store.init(opt.dev ? 'pk1dev.' : 'pk1.');
    Sync.init(CONFIG.endpoint, Store, { fast: opt.instant });
    if (opt.dev && opt.reset) {
      Store.clearAll();
      Sync.clear();
    }
    bind();
    Sync.watch(renderSync);
    Sync.wake();
    stage = new window.PKStage();
    if (opt.dev) {
      el.devBadge.hidden = false;
      el.devBadge.textContent = '개발용 · 쿼터당 ' + opt.n + '판' + (opt.auto ? ' · 자동' : '');
      window.__pk = function () {
        return { session: S, rows: rows, goals: goals, phase: phase, screen: shownScreen, paused: paused, rotated: rotated,
                 practice: practice ? practice.i : -1, fingers: Object.keys(fingers).length, sync: Sync.status() };
      };
    }
    checkRotation();
    var saved = Store.loadSession();
    if (saved && saved.v === 1 && Core.isValidPid(saved.pid)) {
      S = saved;
      if (S.stage === 'done') {
        // 올리지 못한 기록이 남아 있으면 다시 보낸다
        if (Sync.on() && S.reconsent !== 0 && !(S.up && S.up.end && allQuartersQueued())) restoreGame();
        sync();
        showResult(true);
        return;
      }
      // 개발용 옵션(판수, 시작 쿼터)이 달라졌으면 새로 시작한다
      if (S.n === opt.n && S.startQ === opt.startQ && !!S.dev === opt.dev) {
        show('resume');
        autoClick(el.btnResume);
        return;
      }
    }
    S = null;
    showIntro();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot, false);
  else boot();
})();
