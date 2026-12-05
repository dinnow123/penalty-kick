/* 검사용: docs/ 를 내보내는 작은 서버.

   설정 파일의 저장 주소는 항상 바꿔서 내보낸다. address를 주지 않으면 비운다.
   그래서 설정 파일에 실제 저장 주소가 들어 있어도, 검사가 실제 시트에 기록을 올리는 일은 없다. */

'use strict';

const http = require('http');
const fs = require('fs');
const path = require('path');

const ROOT = path.join(__dirname, '..', 'docs');
const CONFIG_TEXT = fs.readFileSync(path.join(ROOT, 'js', 'config.js'), 'utf8');
const VERSION = /version: '([^']+)'/.exec(CONFIG_TEXT)[1];
const TYPES = {
  '.html': 'text/html; charset=utf-8', '.js': 'application/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8'
};

// 설정 파일의 글에서 저장 주소만 바꾼 것(source를 주면 그 글에서 바꾼다)
function configWith(address, source) {
  const wanted = "endpoint: '" + (address || '') + "'";
  const text = (source === undefined ? CONFIG_TEXT : source).replace(/endpoint: '[^']*'/, wanted);
  if (text.indexOf(wanted) < 0) throw new Error('설정 파일에서 endpoint 자리를 찾지 못함');
  return text;
}

function serveGame(address) {
  const config = configWith(address);
  return new Promise(function (resolve) {
    const server = http.createServer(function (req, res) {
      let p = decodeURIComponent(req.url.split('?')[0]);
      if (p === '/') p = '/index.html';
      const file = path.normalize(path.join(ROOT, p));
      if (file.indexOf(ROOT) !== 0 || !fs.existsSync(file) || fs.statSync(file).isDirectory()) {
        res.writeHead(404);
        res.end('없음');
        return;
      }
      res.writeHead(200, { 'Content-Type': TYPES[path.extname(file)] || 'application/octet-stream', 'Cache-Control': 'no-store' });
      res.end(p === '/js/config.js' ? config : fs.readFileSync(file));
    });
    server.listen(0, '127.0.0.1', function () {
      resolve(server);
    });
  });
}

module.exports = { ROOT: ROOT, VERSION: VERSION, configWith: configWith, serveGame: serveGame };
