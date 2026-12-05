#!/usr/bin/env node
/* docs/js/core.js가 Python 기준 구현과 똑같은 결과를 내는지 테스트 벡터로 대조한다.
   사용법: node tests/check_js_core.js */
'use strict';
var path = require('path');
var fs = require('fs');
var core = require(path.join(__dirname, '..', 'docs', 'js', 'core.js'));
var vectors = JSON.parse(fs.readFileSync(path.join(__dirname, 'vectors', 'vectors.json'), 'utf8'));

var checks = 0;
var failures = [];
function same(label, got, want) {
  checks += 1;
  var a = JSON.stringify(got);
  var b = JSON.stringify(want);
  if (a !== b) {
    var at = 0;
    while (at < a.length && a.charAt(at) === b.charAt(at)) at += 1;
    failures.push(label + ': ' + at + '번째 글자부터 다름 (나온 값 ' + a.slice(Math.max(0, at - 10), at + 30) +
      ' / 기준 ' + b.slice(Math.max(0, at - 10), at + 30) + ')');
  }
}
function lr(values) { return values.map(function (v) { return 'LR'.charAt(v); }).join(''); }
function fromLR(text) { return text.split('').map(function (c) { return c === 'R' ? 1 : 0; }); }

vectors.rng.forEach(function (v) {
  var r = new core.Mulberry32(v.seed);
  same('rng u32 seed=' + v.seed, v.u32.map(function () { return r.nextU32(); }), v.u32);
  var r2 = new core.Mulberry32(v.seed);
  same('rng below seed=' + v.seed, v.below_args.map(function (n) { return r2.below(n); }), v.below);
  var r3 = new core.Mulberry32(v.seed);
  var items = [];
  for (var i = 0; i < 30; i++) items.push(i);
  r3.shuffle(items);
  same('rng shuffle seed=' + v.seed, items, v.shuffle30);
  same('sub_seed seed=' + v.seed, v.sub_seeds.map(function (_, i) { return core.subSeed(v.seed, i); }), v.sub_seeds);
});

vectors.fnv1a32.forEach(function (v) {
  same('fnv1a32 ' + v.text, core.fnv1a32(v.text), v.hash);
});

vectors.schedule.forEach(function (v) {
  var s = core.makeSchedule(v.n, v.block, v.total_saves, new core.Mulberry32(v.seed));
  same('schedule seed=' + v.seed, s.join(''), v.schedule);
});

vectors.engine.forEach(function (c) {
  same('engine ' + c.name + ' seed', core.fnv1a32(c.pid), c.seed);
  var engine = new core.Engine(c.seed, { nPerQuarter: c.n_per_quarter, block: c.block, predictorOptions: c.options });
  var shots = fromLR(c.shots);
  var rows = [];
  for (var i = 0; i < shots.length; i++) {
    var plan = engine.prepare();
    var again = engine.prepare();
    if (plan !== again) failures.push('engine ' + c.name + ': prepare()를 두 번 부르면 계획이 달라짐');
    // 읽는 골키퍼는 터치 전에 방향이 정해져 있어야 한다
    if (plan.mode !== 'sched' && plan.keeper !== 0 && plan.keeper !== 1) failures.push('engine ' + c.name + ': 방향 미정');
    rows.push(engine.resolve(shots[i]));
  }
  same('engine ' + c.name + ' finished', engine.finished(), true);
  same('engine ' + c.name + ' keeper', lr(rows.map(function (r) { return r.keeper; })), c.expect.keeper);
  same('engine ' + c.name + ' goal', rows.map(function (r) { return r.goal; }).join(''), c.expect.goal);
  same('engine ' + c.name + ' gk_mode', rows.map(function (r) { return r.gk_mode; }).join(','), c.expect.gk_mode);
  same('engine ' + c.name + ' gk_plan', rows.map(function (r) { return r.gk_plan; }).join(','), c.expect.gk_plan);
  same('engine ' + c.name + ' gk_lvl', rows.map(function (r) { return r.gk_lvl; }).join(','), c.expect.gk_lvl);
  // 골키퍼의 단계 기록은 그 판에 골키퍼로 쓰인 예측기의 단계와 같아야 하고, 무관한 판에서는 비어 있어야 한다
  same('engine ' + c.name + ' gk_lvl 일관성', rows.map(function (r) { return r.gk_lvl; }).join(','),
    rows.map(function (r) { return r.gk_mode === 'sched' ? '' : r[r.gk_mode.toLowerCase() + '_lvl']; }).join(','));
  same('engine ' + c.name + ' practice', core.practiceSchedule(c.seed).join(''), c.expect.practice);
  ['p1', 'p2', 'p3'].forEach(function (p) {
    same('engine ' + c.name + ' ' + p, lr(rows.map(function (r) { return r[p]; })), c.expect[p]);
    same('engine ' + c.name + ' ' + p + '_lvl', rows.map(function (r) { return r[p + '_lvl']; }).join(','), c.expect[p + '_lvl']);
    same('engine ' + c.name + ' ' + p + '_hit', rows.map(function (r) { return r[p + '_hit']; }).join(''),
      rows.map(function (r) { return r[p] === r.shot ? 1 : 0; }).join(''));
  });
  // 중간까지의 슛 기록으로 되살린 뒤 이어서 해도 결과가 같아야 한다
  var cut = Math.floor(shots.length * 0.37);
  var restored = core.replay(c.seed, shots.slice(0, cut), { nPerQuarter: c.n_per_quarter, block: c.block, predictorOptions: c.options });
  var rest = [];
  for (var j = cut; j < shots.length; j++) {
    restored.engine.prepare();
    rest.push(restored.engine.resolve(shots[j]));
  }
  same('engine ' + c.name + ' 이어 하기', lr(restored.rows.concat(rest).map(function (r) { return r.keeper; })), c.expect.keeper);
});

vectors.codec.forEach(function (v, i) {
  var a = v.args;
  var code = core.encodeCode(v.pid, fromLR(v.shots), fromLR(v.keepers), v.n_quarters, v.n_per_quarter, {
    completed: a.completed, reconsent: a.reconsent, changed: a.changed, read: a.read, dev: a.dev,
    includeData: a.include_data !== false, goals: a.goals
  });
  same('codec #' + i + ' ' + v.pid, code, v.code);
});

vectors.reward.forEach(function (v) {
  var r = core.reward(v.goals);
  same('reward ' + v.goals, [r.goals, r.base, r.bonus, r.total, core.rewardText(v.goals)].join('|'),
    [v.goals, v.base, v.bonus, v.total, v.text].join('|'));
});

for (var k = 0; k < 200; k++) {
  var pid = core.randomPid();
  if (!core.isValidPid(pid)) failures.push('randomPid가 잘못된 ID를 만듦: ' + pid);
}
same('crc32("123456789")', core.crc32([49, 50, 51, 52, 53, 54, 55, 56, 57]), 0xCBF43926);

if (failures.length) {
  console.log('실패 ' + failures.length + '건 / 검사 ' + checks + '건');
  failures.slice(0, 20).forEach(function (f) { console.log('  ' + f); });
  process.exit(1);
}
console.log('JavaScript와 Python 일치: 검사 ' + checks + '건 모두 통과');
