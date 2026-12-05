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
    this.tip.style.top = px(g.spotY + g.ballD * 1.3);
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

  Stage.prototype.showResult = function (goal) {
    this.label.textContent = goal ? '골!' : '선방';
    this.label.className = goal ? 'label on scored' : 'label on';
  };

  root.PKStage = Stage;
})(typeof self !== 'undefined' ? self : this);
