/* 구글 스프레드시트와 Apps Script를 흉내 낸 것(검사용).

   apps_script/Code.gs를 고치지 않고 그대로 읽어 들여 가짜 시트 위에서 돌린다.
   실제 시트보다 까다롭게 군다: 시트 밖의 범위를 쓰면 오류를 내고, 수식으로 읽힐 글이 그대로 들어오면 적어 둔다.

   loadServer()      서버 코드를 가짜 시트에 올린다
   startEndpoint()   그 서버를 실제 주소처럼 HTTP로 연다(POST /exec → 302 → 다른 주소의 /echo) */

'use strict';

const fs = require('fs');
const http = require('http');
const path = require('path');
const vm = require('vm');

const CODE = path.join(__dirname, '..', 'apps_script', 'Code.gs');
const TEXT = '@';   // '일반 텍스트' 서식

function whole(value, least, name) {
  if (typeof value !== 'number' || Math.floor(value) !== value || value < least) throw new Error(name + '가 잘못됨: ' + value);
}

class FakeRange {
  constructor(sheet, row, col, numRows, numCols) {
    this.sheet = sheet;
    this.row = row;
    this.col = col;
    this.numRows = numRows;
    this.numCols = numCols;
  }

  getValues() {
    const out = [];
    for (let r = 0; r < this.numRows; r++) {
      out.push(this.sheet.cells[this.row - 1 + r].slice(this.col - 1, this.col - 1 + this.numCols));
    }
    return out;
  }

  setValues(values) {
    if (!Array.isArray(values) || values.length !== this.numRows) throw new Error('줄 수가 범위와 다름');
    for (let r = 0; r < this.numRows; r++) {
      if (!Array.isArray(values[r]) || values[r].length !== this.numCols) throw new Error('칸 수가 범위와 다름');
      for (let c = 0; c < this.numCols; c++) this.sheet.store(this.row - 1 + r, this.col - 1 + c, values[r][c]);
    }
    return this;
  }

  setNumberFormat(format) {
    for (let r = 0; r < this.numRows; r++) {
      for (let c = 0; c < this.numCols; c++) this.sheet.formats[this.row - 1 + r][this.col - 1 + c] = format;
    }
    return this;
  }
}

class FakeSheet {
  constructor(book, name) {
    this.book = book;
    this.name = name;
    this.maxRows = book.options.gridRows || 1000;
    this.maxCols = book.options.gridCols || 26;
    this.frozen = 0;
    this.cells = [];
    this.formats = [];
    for (let r = 0; r < this.maxRows; r++) this.addBlankRow(r);
  }

  addBlankRow(at) {
    this.cells.splice(at, 0, new Array(this.maxCols).fill(''));
    this.formats.splice(at, 0, new Array(this.maxCols).fill(''));
  }

  // 값을 칸에 넣는다. 서식에 따라 실제 시트가 하는 것처럼 바꿔 넣는다.
  store(r, c, value) {
    const text = this.formats[r][c] === TEXT;
    let kept = value;
    if (value === null || value === undefined || (typeof value === 'object' && !(value instanceof Date))) {
      throw new Error('칸에 넣을 수 없는 값: ' + value);
    }
    if (typeof value === 'string') {
      if (value.charAt(0) === "'") {
        kept = value.slice(1);                                   // 맨 앞의 작은따옴표: 글자 그대로 두라는 표시
      } else if (/^[=+\-@]/.test(value)) {
        this.book.problems.push(this.name + ': 수식으로 읽힐 글이 그대로 들어옴 → ' + value.slice(0, 30));
      } else if (!text && value.trim() !== '' && isFinite(Number(value))) {
        kept = Number(value);                                    // 서식이 자동이면 숫자처럼 생긴 글은 숫자가 된다
      } else if (!text && /^\d{4}-\d{2}-\d{2}T/.test(value)) {
        kept = new Date(value);                                  // 날짜처럼 생긴 글은 날짜가 된다
      }
    } else if (typeof value === 'number') {
      if (!isFinite(value)) throw new Error('칸에 넣을 수 없는 숫자');
      if (text && !this.book.options.keepNumbers) kept = String(value);
    } else if (typeof value === 'boolean') {
      kept = value ? 'TRUE' : 'FALSE';
    }
    this.cells[r][c] = kept;
  }

  getRange(row, col, numRows, numCols) {
    if (numRows === undefined) numRows = 1;
    if (numCols === undefined) numCols = 1;
    whole(row, 1, '줄');
    whole(col, 1, '열');
    whole(numRows, 1, '줄 수');
    whole(numCols, 1, '열 수');
    if (row + numRows - 1 > this.maxRows || col + numCols - 1 > this.maxCols) {
      throw new Error(this.name + ': 범위가 시트 밖으로 나감 (' + [row, col, numRows, numCols].join(', ') + ')');
    }
    return new FakeRange(this, row, col, numRows, numCols);
  }

  getMaxRows() { return this.maxRows; }
  getMaxColumns() { return this.maxCols; }
  getFrozenRows() { return this.frozen; }
  setFrozenRows(count) { this.frozen = count; }

  getLastRow() {
    for (let r = this.maxRows - 1; r >= 0; r--) {
      if (this.cells[r].some(function (v) { return v !== ''; })) return r + 1;
    }
    return 0;
  }

  getLastColumn() {
    let last = 0;
    for (let r = 0; r < this.maxRows; r++) {
      for (let c = this.maxCols - 1; c >= last; c--) {
        if (this.cells[r][c] !== '') {
          last = c + 1;
          break;
        }
      }
    }
    return last;
  }

  insertRowsAfter(after, count) {
    whole(after, 1, '줄');
    whole(count, 1, '줄 수');
    if (after > this.maxRows) throw new Error(this.name + ': 없는 줄 뒤에 끼워 넣으려 함');
    for (let i = 0; i < count; i++) this.addBlankRow(after + i);
    this.maxRows += count;
  }

  insertColumnsAfter(after, count) {
    whole(after, 1, '열');
    whole(count, 1, '열 수');
    if (after > this.maxCols) throw new Error(this.name + ': 없는 열 뒤에 끼워 넣으려 함');
    for (let r = 0; r < this.maxRows; r++) {
      for (let i = 0; i < count; i++) {
        this.cells[r].splice(after + i, 0, '');
        this.formats[r].splice(after + i, 0, '');
      }
    }
    this.maxCols += count;
  }

  deleteRows(position, count) {
    whole(position, 1, '줄');
    whole(count, 1, '줄 수');
    if (position + count - 1 > this.maxRows) throw new Error(this.name + ': 없는 줄을 지우려 함');
    if (count >= this.maxRows - this.frozen) throw new Error(this.name + ': 고정하지 않은 줄을 모두 지울 수는 없음');
    this.cells.splice(position - 1, count);
    this.formats.splice(position - 1, count);
    this.maxRows -= count;
  }

  // ----- 검사에서 들여다볼 때 쓰는 것(실제 시트에는 없는 기능) -----

  // 열 이름을 붙인 줄들
  records() {
    const last = this.getLastRow();
    const width = this.getLastColumn();
    const out = [];
    for (let r = 1; r < last; r++) {
      const item = {};
      for (let c = 0; c < width; c++) item[String(this.cells[0][c])] = this.cells[r][c];
      out.push(item);
    }
    return out;
  }

  // 파일 > 다운로드 > CSV 로 받는 것과 같은 모양
  toCsv() {
    const last = this.getLastRow();
    const width = this.getLastColumn();
    const lines = [];
    for (let r = 0; r < last; r++) {
      lines.push(this.cells[r].slice(0, width).map(function (value) {
        const text = value instanceof Date ? value.toISOString() : String(value);
        return /[",\r\n]/.test(text) ? '"' + text.replace(/"/g, '""') + '"' : text;
      }).join(','));
    }
    return lines.join('\r\n') + '\r\n';
  }

  allText(fromRow) {
    for (let r = fromRow - 1; r < this.maxRows; r++) {
      if (this.formats[r].some(function (f) { return f !== TEXT; })) return false;
    }
    return true;
  }
}

class FakeBook {
  constructor(options) {
    this.options = options || {};
    this.sheets = [];
    this.problems = [];     // 수식으로 읽힐 글이 들어오는 등, 있어서는 안 되는 일
    this.failNext = '';     // 다음 한 번은 이 말로 오류를 낸다(시트가 잠깐 안 되는 상황)
  }

  getSheetByName(name) {
    if (this.failNext) {
      const message = this.failNext;
      this.failNext = '';
      throw new Error(message);
    }
    return this.sheets.filter(function (s) { return s.name === name; })[0] || null;
  }

  insertSheet(name) {
    if (this.sheets.some(function (s) { return s.name === name; })) throw new Error('같은 이름의 시트가 이미 있음: ' + name);
    const sheet = new FakeSheet(this, name);
    this.sheets.push(sheet);
    return sheet;
  }

  sheet(name) {
    return this.sheets.filter(function (s) { return s.name === name; })[0] || null;
  }

  records(name) {
    const sheet = this.sheet(name);
    return sheet ? sheet.records() : [];
  }

  csv(name) {
    const sheet = this.sheet(name);
    return sheet ? sheet.toCsv() : '';
  }
}

/* 서버 코드를 가짜 시트에 올린다.
   options.keepNumbers  '일반 텍스트' 칸에 숫자를 넣었을 때 숫자로 남는다고 볼지(실제 동작이 어느 쪽이어도 되게 양쪽으로 검사)
   options.gridRows     새 시트의 줄 수(기본 1000) */
function loadServer(options) {
  const book = new FakeBook(options);
  let held = false;
  const server = {
    book: book,
    lockBusy: false,
    unbound: false,
    post: function (text) {
      const out = sandbox.doPost({ postData: { contents: text, type: 'text/plain' } });
      return { text: out.getContent(), mime: out.mime };
    },
    send: function (body) {
      return JSON.parse(server.post(typeof body === 'string' ? body : JSON.stringify(body)).text);
    },
    get: function () {
      return sandbox.doGet().getContent();
    }
  };
  const sandbox = {
    // unbound: 스프레드시트에 묶이지 않은 곳에 코드를 붙여 넣은 경우(실제로는 null이 온다)
    SpreadsheetApp: { getActiveSpreadsheet: function () { return server.unbound ? null : book; } },
    LockService: {
      getScriptLock: function () {
        return {
          waitLock: function () {
            if (server.lockBusy || held) throw new Error('Lock timeout');
            held = true;
          },
          releaseLock: function () { held = false; }
        };
      }
    },
    ContentService: {
      MimeType: { JSON: 'application/json' },
      createTextOutput: function (text) {
        return {
          text: String(text), mime: 'text/plain',
          setMimeType: function (mime) { this.mime = mime; return this; },
          getContent: function () { return this.text; }
        };
      }
    }
  };
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(CODE, 'utf8'), sandbox, { filename: 'Code.gs' });
  server.sandbox = sandbox;
  return server;
}

function listen(handler) {
  return new Promise(function (resolve) {
    const srv = http.createServer(handler);
    srv.listen(0, '127.0.0.1', function () {
      resolve(srv);
    });
  });
}

/* 서버를 실제 주소처럼 연다. 실제 주소는 POST를 받으면 처리한 뒤 다른 주소로 넘기고(302), 답은 거기서 읽힌다.

   돌려주는 것의 mode를 바꾸면 고장을 흉내 낸다(decide 함수를 주면 요청마다 정할 수 있다).
     ok       정상
     down     받지 않고 끊는다(처리하지 않음)
     lost     처리는 했는데 답이 가지 않는다
     http500  오류 답
     busy     처리하지 못했다는 답(잠깐 뒤 다시 보내면 되는 종류)
     html     엉뚱한 페이지가 온다(로그인 화면 등) */
async function startEndpoint(server) {
  const point = { mode: 'ok', decide: null, requests: [], problems: [], replies: {}, count: 0, server: server };
  const cors = { 'Access-Control-Allow-Origin': '*' };

  const echo = await listen(function (req, res) {
    const id = new URL(req.url, 'http://x').searchParams.get('id');
    point.requests.push({ at: 'echo', method: req.method, origin: req.headers.origin || '' });
    if (req.method !== 'GET' || point.replies[id] === undefined) {
      res.writeHead(404, cors);
      res.end();
      return;
    }
    res.writeHead(200, Object.assign({ 'Content-Type': 'application/json; charset=utf-8' }, cors));
    res.end(point.replies[id]);
  });
  const echoBase = 'http://127.0.0.1:' + echo.address().port;

  const exec = await listen(function (req, res) {
    if (req.method === 'OPTIONS') {
      // 실제 주소는 미리 묻는 요청에 답하지 않는다. 이런 요청이 오면 브라우저가 기록을 보내지 못한다.
      point.problems.push('미리 묻는 요청(OPTIONS)이 왔다');
      res.writeHead(405);
      res.end();
      return;
    }
    if (req.method === 'GET') {
      res.writeHead(200, { 'Content-Type': 'text/plain; charset=utf-8' });
      res.end(server.get());
      return;
    }
    const chunks = [];
    req.on('data', function (chunk) { chunks.push(chunk); });
    req.on('end', function () {
      const text = Buffer.concat(chunks).toString('utf8');
      const type = req.headers['content-type'] || '';
      if (type.indexOf('text/plain') !== 0) point.problems.push('글 형식이 text/plain이 아니다: ' + type);
      if (req.headers.cookie) point.problems.push('쿠키가 붙어 왔다');
      let body = null;
      try {
        body = JSON.parse(text);
      } catch (e) {
        body = null;
      }
      point.count += 1;
      const mode = point.decide ? point.decide(body, point.count) : point.mode;
      point.requests.push({
        at: 'exec', mode: mode, kind: body ? body.kind : '', pid: body ? body.pid : '',
        q: body && body.trials ? body.trials.q : '', origin: req.headers.origin || '', size: text.length
      });
      if (mode === 'down') {
        req.socket.destroy();
        return;
      }
      if (mode === 'http500') {
        res.writeHead(500, cors);
        res.end('오류');
        return;
      }
      if (mode === 'html') {
        res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' });
        res.end('<html><body>로그인이 필요합니다</body></html>');
        return;
      }
      const reply = mode === 'busy' ? JSON.stringify({ ok: false, error: 'busy' }) : server.post(text).text;
      if (mode === 'lost') {
        req.socket.destroy();
        return;
      }
      const id = String(point.count);
      point.replies[id] = reply;
      res.writeHead(302, Object.assign({ Location: echoBase + '/echo?id=' + id }, cors));
      res.end();
    });
  });

  point.base = 'http://127.0.0.1:' + exec.address().port;
  point.address = point.base + '/exec';
  point.origins = [point.base, echoBase];
  point.posts = function (mode) {
    return point.requests.filter(function (r) { return r.at === 'exec' && (!mode || r.mode === mode); });
  };
  point.close = function () {
    exec.close();
    echo.close();
  };
  return point;
}

module.exports = { loadServer: loadServer, startEndpoint: startEndpoint, FakeBook: FakeBook };
