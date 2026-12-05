/* 경기장 그리기: 골대, 골키퍼, 공의 자리와 한 판의 움직임.
   어느 쿼터에서나 똑같은 움직임을 쓴다. */
(function (root) {
  'use strict';

  function byId(id) {
    return document.getElementById(id);
  }

  function px(value) {
    return Math.round(value * 10) / 10 + 'px';
  }

  function Stage() {
    this.pitch = byId('pitch');
    this.grass = byId('grass');
    this.goal = byId('goal');
    this.flash = byId('flash');
    this.keeper = byId('keeper');
    this.ball = byId('ball');
    this.label = byId('label');
    this.spot = byId('spot');
    this.tip = byId('practice-tip');
    this.arrowL = byId('arrow-left');
    this.arrowR = byId('arrow-right');
    this.canvas = byId('trail');
    this.pen = this.canvas && this.canvas.getContext ? this.canvas.getContext('2d') : null;
    this.strokes = {};      // 선마다 지나간 점들: 선 번호 → [{ x, y, t }]
    this.trailFrame = 0;
    this.origin = { left: 0, top: 0 };
    this.ratio = 1;
    this.boxBig = this.grass.querySelector('.box.big');
    this.geo = null;
  }

  // 화면 크기에 맞춰 자리를 잡는다. 화면이 보이지 않을 때는 false.
  Stage.prototype.layout = function () {
    var rect = this.pitch.getBoundingClientRect();
    var W = rect.width;
    var H = rect.height;
    if (!W || !H) return false;
    var g = { W: W, H: H, cx: W / 2 };
    this.origin = { left: rect.left, top: rect.top };
    if (this.pen) {
      this.ratio = Math.min(2, window.devicePixelRatio || 1);
      var cw = Math.round(W * this.ratio);
      var ch = Math.round(H * this.ratio);
      if (this.canvas.width !== cw || this.canvas.height !== ch) {
        this.canvas.width = cw;
        this.canvas.height = ch;
      }
    }
    g.lineY = 0.36 * H;                                   // 골라인
    g.goalW = Math.min(0.84 * W, (g.lineY - 64) / 0.36);  // 위쪽 표시줄 아래에 골대가 들어가게
    g.goalH = 0.36 * g.goalW;
    g.spotY = g.lineY + 0.6 * (H - g.lineY);              // 공을 놓는 자리
    g.ballD = 0.105 * g.goalW;
    g.keeperH = 0.82 * g.goalH;
    g.keeperW = 0.44 * g.keeperH;
    g.labelSize = Math.min(0.2 * W, 92);
    g.labelY = g.lineY + 0.27 * (H - g.lineY);
    this.geo = g;

    var s = this.grass.style;
    s.top = px(g.lineY);
    s = this.goal.style;
    s.left = px(g.cx - g.goalW / 2);
    s.top = px(g.lineY - g.goalH);
    s.width = px(g.goalW);
    s.height = px(g.goalH);
    s = this.keeper.style;
    s.left = px(g.cx - g.keeperW / 2);
    s.top = px(g.lineY - g.keeperH + 2);
    s.width = px(g.keeperW);
    s.height = px(g.keeperH);
    s = this.ball.style;
    s.left = px(g.cx - g.ballD / 2);
    s.top = px(g.spotY - g.ballD / 2);
    s.width = px(g.ballD);
    s.height = px(g.ballD);
    s = this.label.style;
    s.top = px(g.labelY - g.labelSize / 2);
    s.fontSize = px(g.labelSize);
    // 잔디 위의 선(잔디의 위쪽 끝이 골라인)
    var field = H - g.lineY;
    s = this.boxBig.style;
    s.left = px(g.cx - 0.47 * W);
    s.width = px(0.94 * W);
    s.height = px(0.8 * field);
    this.spot.style.top = px(g.spotY - g.lineY + g.ballD * 0.42);
    // 연습 안내 글: 공 아래에 두되 화면 아래로 넘치지 않게 올린다
    var tipTop = g.spotY + g.ballD * 1.3;
    var tipH = this.tip.offsetHeight;
    if (tipH) tipTop = Math.max(g.spotY + g.ballD * 0.7, Math.min(tipTop, H - tipH - 20));
    this.tip.style.top = px(tipTop);
    // 공 양옆의 화살표
    var arrow = 0.8 * g.ballD;
    var away = 1.75 * g.ballD;
    s = this.arrowL.style;
    s.left = px(g.cx - away - arrow / 2);
    s.top = px(g.spotY - arrow / 2);
    s.width = px(arrow);
    s.height = px(arrow);
    s = this.arrowR.style;
    s.left = px(g.cx + away - arrow / 2);
    s.top = px(g.spotY - arrow / 2);
    s.width = px(arrow);
    s.height = px(arrow);
    return true;
  };

  // 다음 판을 찰 수 있는 처음 모습으로 되돌린다.
  Stage.prototype.reset = function () {
    this.ball.style.transform = 'translate3d(0,0,0) scale(1)';
    this.keeper.style.transform = 'translate3d(0,0,0) rotate(0deg)';
    this.flash.style.opacity = '0';
    this.label.className = 'label';
  };

  /* 한 판의 움직임.
     fly: 0→1 공이 날아가고 골키퍼가 몸을 날리는 동안, hold: 0→1 결과를 보여 주는 동안 */
  Stage.prototype.pose = function (shot, keeper, goal, fly, hold) {
    var g = this.geo;
    if (!g) return;
    var e = 1 - (1 - fly) * (1 - fly);
    var side = shot ? 1 : -1;
    var dive = keeper ? 1 : -1;
    var bx = side * 0.33 * g.goalW * e;
    var by = (g.lineY - 0.47 * g.goalH - g.spotY) * e;
    var scale = 1 - 0.4 * e;
    if (goal) {
      by -= 0.07 * g.goalH * hold;
      scale -= 0.06 * hold;
    } else {
      by += 0.2 * g.goalH * hold;
      bx -= side * 0.04 * g.goalW * hold;
    }
    this.ball.style.transform = 'translate3d(' + px(bx) + ',' + px(by) + ',0) scale(' + (Math.round(scale * 1000) / 1000) + ')';
    var kx = dive * 0.22 * g.goalW * e;
    var ky = -0.08 * g.goalH * e;
    this.keeper.style.transform = 'translate3d(' + px(kx) + ',' + px(ky) + ',0) rotate(' + (Math.round(dive * 66 * e * 10) / 10) + 'deg)';
    this.flash.style.opacity = goal && fly >= 1 ? String(Math.round(0.34 * (1 - hold) * 100) / 100) : '0';
  };

  // 밀지 않고 손을 뗐을 때: 양옆의 화살표를 한 번 움직여 미는 방향을 알려 준다.
  Stage.prototype.nudge = function () {
    var list = this.pitch.classList;
    if (!list) return;
    list.remove('nudge');
    void this.pitch.offsetWidth;        // 같은 움직임을 처음부터 다시 하게
    list.add('nudge');
  };

  /* 손가락이 지나간 자리에 하얀 선을 그린다. 선은 머리 쪽이 굵고 꼬리로 갈수록 가늘어지며 곧 사라진다.
     어느 판에서나 똑같이, 손가락의 움직임만 보고 그린다. */
  var TRAIL_MS = 260;

  function clock() {
    return (window.performance && window.performance.now) ? window.performance.now() : Date.now();
  }

  Stage.prototype.trailPoint = function (id, clientX, clientY) {
    if (!this.pen || !this.geo) return;
    var line = this.strokes[id] || (this.strokes[id] = []);
    line.push({ x: clientX - this.origin.left, y: clientY - this.origin.top, t: clock() });
    if (line.length > 64) line.shift();
    var self = this;
    if (!this.trailFrame) {
      this.trailFrame = (window.requestAnimationFrame || function (fn) { return window.setTimeout(fn, 16); })(function () {
        self.trailFrame = 0;
        self.drawTrail();
      });
    }
  };

  Stage.prototype.trailClear = function () {
    this.strokes = {};
    if (this.pen) this.pen.clearRect(0, 0, this.canvas.width, this.canvas.height);
  };

  Stage.prototype.drawTrail = function () {
    var pen = this.pen;
    if (!pen || !this.geo) return;
    var now = clock();
    var half = Math.max(4, 0.17 * this.geo.ballD);
    var alive = false;
    pen.setTransform(this.ratio, 0, 0, this.ratio, 0, 0);
    pen.clearRect(0, 0, this.geo.W, this.geo.H);
    for (var id in this.strokes) {
      if (!Object.prototype.hasOwnProperty.call(this.strokes, id)) continue;
      var line = this.strokes[id];
      while (line.length && now - line[0].t >= TRAIL_MS) line.shift();
      if (!line.length) {
        delete this.strokes[id];
        continue;
      }
      alive = true;
      var n = line.length;
      var tail = line[0];
      var head = line[n - 1];
      if (n < 2 || (tail.x === head.x && tail.y === head.y)) continue;
      // 점마다 선의 양쪽 가장자리를 구해 띠 모양으로 칠한다(꼬리는 가늘고 머리는 굵게)
      var left = [];
      var right = [];
      var i;
      for (i = 0; i < n; i++) {
        var before = line[Math.max(0, i - 1)];
        var after = line[Math.min(n - 1, i + 1)];
        var dx = after.x - before.x;
        var dy = after.y - before.y;
        var len = Math.sqrt(dx * dx + dy * dy) || 1;
        var w = half * Math.max(0, 1 - (now - line[i].t) / TRAIL_MS);
        left.push([line[i].x - dy / len * w, line[i].y + dx / len * w]);
        right.push([line[i].x + dy / len * w, line[i].y - dx / len * w]);
      }
      var paint = pen.createLinearGradient(tail.x, tail.y, head.x, head.y);
      paint.addColorStop(0, 'rgba(255,255,255,0)');
      paint.addColorStop(1, 'rgba(255,255,255,0.92)');
      pen.fillStyle = paint;
      pen.beginPath();
      pen.moveTo(left[0][0], left[0][1]);
      for (i = 1; i < n; i++) pen.lineTo(left[i][0], left[i][1]);
      for (i = n - 1; i >= 0; i--) pen.lineTo(right[i][0], right[i][1]);
      pen.closePath();
      pen.fill();
      // 머리 끝은 둥글게
      var tip = half * Math.max(0, 1 - (now - head.t) / TRAIL_MS);
      if (tip > 0.3) {
        pen.fillStyle = 'rgba(255,255,255,0.92)';
        pen.beginPath();
        pen.arc(head.x, head.y, tip, 0, Math.PI * 2);
        pen.fill();
      }
    }
    if (alive) {
      var self = this;
      this.trailFrame = (window.requestAnimationFrame || function (fn) { return window.setTimeout(fn, 16); })(function () {
        self.trailFrame = 0;
        self.drawTrail();
      });
    }
  };

  Stage.prototype.showResult = function (goal) {
    this.label.textContent = goal ? '골!' : '선방';
    this.label.className = goal ? 'label on scored' : 'label on';
  };

  root.PKStage = Stage;
})(typeof self !== 'undefined' ? self : this);
