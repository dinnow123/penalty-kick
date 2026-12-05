/**
 * 승부차기 게임의 기록을 이 스프레드시트에 받아 적는 코드(Google Apps Script).
 *
 * 쓰는 법은 notes/setup_sheets.md 에 있다. 요약:
 *   1) 구글 스프레드시트를 새로 만들고 [확장 프로그램 > Apps Script]를 연다.
 *   2) 이 파일의 내용을 전부 붙여 넣고 저장한다.
 *   3) [배포 > 새 배포 > 웹 앱]으로 배포한다(실행: 나, 액세스: 모든 사용자).
 *
 * 시트 세 장을 스스로 만든다.
 *   trials   : 판 기록(한 줄에 한 판)
 *   sessions : 세션 기록(한 줄에 한 사람)
 *   uploads  : 받은 요청의 기록(언제, 누구, 무엇을, 몇 줄)
 *
 * 이 코드는 이 스프레드시트 하나만 읽고 쓴다.
 *
 * @OnlyCurrentDoc
 */

var FORMAT_VERSION = 1;
var MAX_BODY = 200000;    // 요청 하나의 최대 글자 수
var MAX_TEXT = 600;       // 글 한 칸의 최대 길이
var MAX_ROWS = 200;       // 한 번에 받는 판 기록의 최대 줄 수
var GROW_ROWS = 500;      // 줄이 모자랄 때 한 번에 늘리는 줄 수
var PID_PATTERN = /^[A-HJ-NP-Z][A-HJ-NP-Z2-9]{7}$/;

var TRIAL_COLUMNS = [
  'pid', 'dev', 'q', 't', 'trial', 'shot', 'keeper', 'goal',
  'p1', 'p1_hit', 'p1_lvl', 'p2', 'p2_hit', 'p2_lvl', 'p3', 'p3_hit', 'p3_lvl',
  'gk_mode', 'gk_plan', 'gk_lvl', 'decided_ms', 'shown_ms', 'touch_ms', 'rt_ms', 'away', 'received_at'
];
var SESSION_COLUMNS = [
  'pid', 'dev', 'version', 'started_at', 'ended_at', 'completed', 'reconsent',
  'q_how', 'q_changed', 'q_changed_detail', 'q_read',
  'goals_q1', 'goals_q2', 'goals_q3', 'goals_q4',
  'n_per_quarter', 'n_away', 'resumed',
  'ua', 'platform', 'lang', 'screen_w', 'screen_h', 'dpr', 'inapp', 'code',
  'storage', 'replay_mismatch', 'seq', 'updated_at'
];
var UPLOAD_COLUMNS = ['received_at', 'pid', 'kind', 'q', 'added', 'duplicate', 'note'];

var DIRECTION_FIELDS = { shot: 1, keeper: 1, p1: 1, p2: 1, p3: 1 };
var NUMBER_FIELDS = {
  q: 1, t: 1, trial: 1, goal: 1, p1_hit: 1, p2_hit: 1, p3_hit: 1,
  decided_ms: 1, shown_ms: 1, touch_ms: 1, rt_ms: 1, away: 1
};
var WORD_FIELDS = { p1_lvl: 1, p2_lvl: 1, p3_lvl: 1, gk_mode: 1, gk_plan: 1, gk_lvl: 1 };
// 기록을 빼 달라고 한 사람의 세션 기록에서 남겨 두는 칸(끝까지 했고 빼 달라고 했다는 것만 남긴다)
var KEPT_AFTER_WITHDRAW = { dev: 1, version: 1, started_at: 1, ended_at: 1, n_per_quarter: 1, code: 1 };

// ---------- 들어오는 문 ----------

// 주소를 브라우저로 열었을 때: 배포가 됐는지, 스프레드시트에 닿는지 확인하는 용도
function doGet() {
  var ready = false;
  try {
    ready = !!SpreadsheetApp.getActiveSpreadsheet();
  } catch (err) {
    ready = false;
  }
  return ContentService.createTextOutput(ready
    ? '승부차기 기록 저장: 준비됨'
    : '승부차기 기록 저장: 스프레드시트를 찾지 못했어요. 스프레드시트의 [확장 프로그램 > Apps Script]에서 연 편집 화면에 코드를 붙여 넣어야 해요.');
}

function doPost(e) {
  var out;
  try {
    var text = e && e.postData ? e.postData.contents : '';
    var lock = LockService.getScriptLock();
    lock.waitLock(25000);
    try {
      var book = SpreadsheetApp.getActiveSpreadsheet();
      if (!book) throw new Error('no spreadsheet');
      out = receive(text, book, new Date());
    } finally {
      lock.releaseLock();
    }
  } catch (err) {
    // 잠깐의 문제(시트가 바쁨 등)일 수 있으니 보낸 쪽이 나중에 다시 보내게 한다
    out = { ok: false, error: String(err && err.message ? err.message : err) };
  }
  return ContentService.createTextOutput(JSON.stringify(out)).setMimeType(ContentService.MimeType.JSON);
}

// 요청 글을 읽어 처리한다. 다시 보내도 소용없는 요청(형식이 틀림)에는 drop 표시를 붙여 답한다.
function receive(text, book, now) {
  var body = null;
  try {
    if (typeof text !== 'string' || !text || text.length > MAX_BODY) throw badRequest('size');
    try {
      body = JSON.parse(text);
    } catch (err) {
      throw badRequest('json');
    }
    return handleRequest(body, book, now);
  } catch (err) {
    if (!err || !err.bad) throw err;
    var pid = body && typeof body.pid === 'string' && PID_PATTERN.test(body.pid) ? body.pid : '';
    logUpload(book, now.toISOString(), pid, 'rejected', '', 0, 0, err.message);
    return { ok: false, drop: true, error: err.message };
  }
}

function badRequest(reason) {
  var err = new Error(reason);
  err.bad = true;
  return err;
}

// ---------- 요청 처리 ----------

function handleRequest(body, book, now) {
  if (!body || typeof body !== 'object' || body.v !== FORMAT_VERSION) throw badRequest('version');
  var pid = typeof body.pid === 'string' ? body.pid : '';
  if (!PID_PATTERN.test(pid)) throw badRequest('pid');
  var kind = String(body.kind || '');
  if (kind !== 'quarter' && kind !== 'finish' && kind !== 'withdraw') throw badRequest('kind');
  var dev = body.dev ? 1 : 0;
  var stamp = now.toISOString();
  var given = body.session && typeof body.session === 'object' ? body.session : null;

  var sessions = openSheet(book, 'sessions', SESSION_COLUMNS);
  var found = findRow(sessions, pid);
  var withdrawn = found !== null && String(found.values.reconsent) === '0';
  var out = { ok: true };

  if (kind === 'withdraw') {
    out.removed = removeTrials(openSheet(book, 'trials', TRIAL_COLUMNS), pid);
    var kept = { pid: pid, completed: 1, reconsent: 0, updated_at: stamp };
    for (var key in KEPT_AFTER_WITHDRAW) {
      var value = given && given[key] !== undefined ? given[key] : (found ? found.values[key] : '');
      kept[key] = cleanValue(value);
    }
    writeRow(sessions, found ? found.row : 0, kept);
    logUpload(book, stamp, pid, kind, '', 0, 0, '지운 판 기록 ' + out.removed + '줄');
    return out;
  }
  if (withdrawn) {
    // 빼 달라고 한 사람의 기록은 늦게 도착해도 다시 받지 않는다
    out.withdrawn = true;
    logUpload(book, stamp, pid, kind, '', 0, 0, '빼 달라고 한 참여자라 받지 않음');
    return out;
  }

  var q = '';
  if (body.trials && body.trials.rows && body.trials.rows.length) {
    var result = addTrials(openSheet(book, 'trials', TRIAL_COLUMNS), pid, dev, body.trials, stamp);
    out.added = result.added;
    out.duplicate = result.duplicate;
    q = cleanValue(body.trials.q);
  }
  if (given) {
    // 더 새로운 기록이 이미 와 있으면 덮어쓰지 않는다(요청이 순서가 바뀌어 도착하는 경우)
    var newer = found !== null && (
      (Number(found.values.seq) || 0) > (Number(given.seq) || 0) ||
      (String(found.values.completed) === '1' && String(given.completed) !== '1'));
    if (!newer) {
      var record = {};
      for (var i = 0; i < SESSION_COLUMNS.length; i++) {
        var name = SESSION_COLUMNS[i];
        record[name] = cleanValue(given[name]);
      }
      record.pid = pid;
      record.dev = dev;
      record.updated_at = stamp;
      writeRow(sessions, found ? found.row : 0, record);
    }
  }
  logUpload(book, stamp, pid, kind, q, out.added || 0, out.duplicate || 0, '');
  return out;
}

// 판 기록을 덧붙인다. 이미 있는 판(같은 사람의 같은 판 번호)은 건너뛴다.
function addTrials(sheet, pid, dev, trials, stamp) {
  var cols = trials.cols;
  var rows = trials.rows;
  if (!cols || !cols.length || !rows || rows.length > MAX_ROWS) throw badRequest('rows');
  var place = columnPlaces(sheet);
  var width = sheet.getLastColumn();
  var have = {};
  var last = sheet.getLastRow();
  if (last > 1) {
    var low = Math.min(place.pid, place.trial);
    var high = Math.max(place.pid, place.trial);
    var old = sheet.getRange(2, low + 1, last - 1, high - low + 1).getValues();
    for (var r = 0; r < old.length; r++) {
      if (String(old[r][place.pid - low]) === pid) have[String(Number(old[r][place.trial - low]))] = true;
    }
  }
  var add = [];
  var duplicate = 0;
  for (var i = 0; i < rows.length; i++) {
    var item = {};
    for (var c = 0; c < cols.length; c++) item[String(cols[c])] = rows[i] ? rows[i][c] : undefined;
    var record = { pid: pid, dev: dev, received_at: stamp };
    for (var n = 0; n < TRIAL_COLUMNS.length; n++) {
      var name = TRIAL_COLUMNS[n];
      var value = item[name];
      if (DIRECTION_FIELDS[name]) {
        if (value !== 'L' && value !== 'R') throw badRequest('direction');
        record[name] = value;
      } else if (NUMBER_FIELDS[name]) {
        if (typeof value !== 'number' || !isFinite(value) || value < 0 || value > 1e10) throw badRequest('number');
        record[name] = Math.round(value);
      } else if (WORD_FIELDS[name]) {
        var word = value === undefined || value === null ? '' : String(value);
        if (!/^[A-Za-z0-9]{0,8}$/.test(word)) throw badRequest('word');
        record[name] = word;
      }
    }
    var key = String(record.trial);
    if (have[key]) {
      duplicate += 1;
      continue;
    }
    have[key] = true;
    add.push(toLine(record, place, width));
  }
  if (add.length) {
    needRows(sheet, last + add.length);
    sheet.getRange(last + 1, 1, add.length, width).setValues(add);
  }
  return { added: add.length, duplicate: duplicate };
}

// 한 사람의 판 기록을 모두 지운다. 지운 줄 수를 돌려준다.
function removeTrials(sheet, pid) {
  var last = sheet.getLastRow();
  if (last < 2) return 0;
  var place = columnPlaces(sheet);
  var values = sheet.getRange(2, place.pid + 1, last - 1, 1).getValues();
  var removed = 0;
  var end = -1;       // 지울 묶음의 마지막 줄(values 기준)
  // 아래에서부터, 이어진 줄은 한 번에 지운다
  for (var r = values.length - 1; r >= -1; r--) {
    var match = r >= 0 && String(values[r][0]) === pid;
    if (match) {
      if (end < 0) end = r;
    } else if (end >= 0) {
      var count = end - r;
      // 시트에는 열 이름 줄 말고도 한 줄은 남아 있어야 한다
      if (sheet.getMaxRows() - count < 2) growRows(sheet, 1);
      sheet.deleteRows(r + 3, count);
      removed += count;
      end = -1;
    }
  }
  return removed;
}

function logUpload(book, stamp, pid, kind, q, added, duplicate, note) {
  var sheet = openSheet(book, 'uploads', UPLOAD_COLUMNS);
  writeRow(sheet, 0, {
    received_at: stamp, pid: pid, kind: kind, q: q, added: added, duplicate: duplicate, note: cleanValue(note)
  });
}

// ---------- 시트 다루기 ----------

// 시트를 찾거나 만든다. 첫 줄은 열 이름이고, 없는 열 이름은 오른쪽에 덧붙인다.
function openSheet(book, name, columns) {
  var sheet = book.getSheetByName(name);
  if (!sheet) {
    sheet = book.insertSheet(name);
    // 전부 '일반 텍스트'로: 숫자나 날짜, 수식으로 멋대로 바뀌지 않게 한다
    sheet.getRange(1, 1, sheet.getMaxRows(), sheet.getMaxColumns()).setNumberFormat('@');
  }
  var width = sheet.getLastColumn();
  var header = width ? sheet.getRange(1, 1, 1, width).getValues()[0] : [];
  var missing = [];
  for (var i = 0; i < columns.length; i++) {
    if (header.indexOf(columns[i]) < 0) missing.push(columns[i]);
  }
  if (missing.length) {
    var short = width + missing.length - sheet.getMaxColumns();
    if (short > 0) {
      var before = sheet.getMaxColumns();
      sheet.insertColumnsAfter(before, short);
      sheet.getRange(1, before + 1, sheet.getMaxRows(), short).setNumberFormat('@');
    }
    sheet.getRange(1, width + 1, 1, missing.length).setValues([missing]);
    if (!width) sheet.setFrozenRows(1);
  }
  return sheet;
}

// 맨 아래에 빈 줄을 덧붙인다('일반 텍스트'로).
function growRows(sheet, count) {
  var before = sheet.getMaxRows();
  sheet.insertRowsAfter(before, count);
  sheet.getRange(before + 1, 1, count, sheet.getMaxColumns()).setNumberFormat('@');
}

// needed번째 줄까지 쓸 수 있게 한다.
function needRows(sheet, needed) {
  var short = needed - sheet.getMaxRows();
  if (short > 0) growRows(sheet, Math.max(short, GROW_ROWS));
}

// 열 이름 → 자리(0부터)
function columnPlaces(sheet) {
  var header = sheet.getRange(1, 1, 1, sheet.getLastColumn()).getValues()[0];
  var place = {};
  for (var i = 0; i < header.length; i++) {
    var name = String(header[i]);
    if (name !== '' && place[name] === undefined) place[name] = i;
  }
  return place;
}

function toLine(record, place, width) {
  var line = [];
  for (var i = 0; i < width; i++) line.push('');
  for (var key in record) {
    if (place[key] !== undefined) line[place[key]] = record[key];
  }
  return line;
}

// pid가 같은 줄을 찾는다. { row: 줄 번호, values: {열 이름: 값} } 또는 null
function findRow(sheet, pid) {
  var last = sheet.getLastRow();
  if (last < 2) return null;
  var place = columnPlaces(sheet);
  var values = sheet.getRange(2, 1, last - 1, sheet.getLastColumn()).getValues();
  for (var r = values.length - 1; r >= 0; r--) {
    if (String(values[r][place.pid]) === pid) {
      var found = {};
      for (var key in place) found[key] = values[r][place[key]];
      return { row: r + 2, values: found };
    }
  }
  return null;
}

// 한 줄을 적는다. row가 0이면 맨 아래에 덧붙이고, 아니면 그 줄을 통째로 고쳐 쓴다(적지 않은 칸은 비운다).
function writeRow(sheet, row, record) {
  var width = sheet.getLastColumn();
  var target = row || sheet.getLastRow() + 1;
  needRows(sheet, target);
  sheet.getRange(target, 1, 1, width).setValues([toLine(record, columnPlaces(sheet), width)]);
}

// 시트에 적을 값으로 다듬는다: 길이를 자르고, 수식으로 읽힐 글은 글자로 남게 한다.
function cleanValue(value) {
  if (typeof value === 'number') return isFinite(value) ? value : '';
  if (value === null || value === undefined || typeof value === 'object') return '';
  var text = String(value).replace(/[\u0000-\u0009\u000b-\u001f]/g, ' ').slice(0, MAX_TEXT);
  if (/^[=+\-@']/.test(text)) text = "'" + text;
  return text;
}
