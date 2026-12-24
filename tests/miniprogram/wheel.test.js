const test = require('node:test');
const assert = require('node:assert/strict');
const {
  validateOptions, uniformIndex, targetRotation, pointerIndex, drawWheel, MAX_OPTIONS,
} = require('../../miniprogram/utils/wheel');

const rows = labels => labels.map((text, id) => ({ id: id + 1, text }));
const space = 2 ** 32;

test('轮盘支持自定义数量和文字，禁止空项及重复项', () => {
  assert.deepEqual(validateOptions(rows([' 火锅 ', '烧烤'])), { labels: ['火锅', '烧烤'], error: '' });
  for (const labels of [['一项'], ['', '烧烤'], ['火锅', ' 火锅 '], ['A', 'a'], ['x'.repeat(41), '烧烤'], Array(51).fill('选项')]) {
    assert.ok(validateOptions(rows(labels)).error);
  }
  assert.equal(validateOptions(rows(Array.from({ length: MAX_OPTIONS }, (_, i) => `选项${i + 1}`))).error, '');
});

test('等概率随机索引覆盖每一个选项，并拒绝不均匀的尾部整数', () => {
  for (let n = 2; n <= MAX_OPTIONS; n += 1) {
    for (let i = 0; i < n; i += 1) {
      assert.equal(uniformIndex(n, () => i / space), i);
    }
  }
  let count = 0;
  const samples = [(space - 1) / space, 2 / space];
  assert.equal(uniformIndex(3, () => samples[count++]), 2);
  assert.equal(count, 2, '尾部无法均分的整数应被拒绝后重抽');
});

test('不同人数、不同初始角度下转盘停止后指针总是指向选中项', () => {
  for (let n = 2; n <= MAX_OPTIONS; n += 1) {
    for (let i = 0; i < n; i += 1) {
      for (const start of [0, 75, 359.5, 892, -42]) {
        const end = targetRotation(start, i, n);
        assert.equal(pointerIndex(end, n), i);
      }
    }
  }
});

function fakeContext() {
  const arcs = [];
  const text = [];
  const ctx = {
    clearRect() {}, beginPath() {}, moveTo() {}, closePath() {}, fill() {}, stroke() {},
    save() {}, restore() {}, translate() {}, rotate() {}, scale() {},
    arc(x, y, r, start, end) { arcs.push({ x, y, r, start, end }); },
    fillText(label) { text.push(label); },
  };
  return { ctx, arcs, text };
}

test('轮盘绘制等面积扇区，选项较多时使用对应编号', () => {
  const fake = fakeContext();
  drawWheel(fake.ctx, 300, 300, Array.from({ length: 25 }, (_, i) => `选项${i + 1}`), 123);
  assert.equal(fake.arcs.length, 27); // 25 个扇区 + 外环和圆心
  for (const arc of fake.arcs.slice(0, 25)) {
    assert.ok(Math.abs(arc.end - arc.start - 2 * Math.PI / 25) < 1e-10);
  }
  assert.deepEqual(fake.text, Array.from({ length: 25 }, (_, i) => String(i + 1)));
});

let captured;
const storage = {};
let navigated = '';
let fakeCanvas;
global.Page = definition => { captured = definition; };
global.wx = {
  getStorageSync(key) { return storage[key]; },
  setStorageSync(key, value) { storage[key] = value; },
  showModal(options) { options.success({ confirm: true }); },
  navigateTo(options) { navigated = options.url; },
  getWindowInfo() { return { pixelRatio: 2 }; },
  createSelectorQuery() {
    return {
      select() { return this; }, fields() { return this; },
      exec(callback) { callback([{ node: fakeCanvas, width: 300, height: 300 }]); },
    };
  },
};

require('../../miniprogram/pages/wheel/wheel.js');
const wheelDef = captured;
require('../../miniprogram/pages/lobby/lobby.js');
const lobbyDef = captured;

function instantiate(definition) {
  const page = Object.create(definition);
  page.data = JSON.parse(JSON.stringify(definition.data));
  page.setData = (patch, done) => { Object.assign(page.data, patch); if (done) done(); };
  return page;
}

function freshWheel() {
  delete storage.party_wheel_options_v1;
  const page = instantiate(wheelDef);
  page.onLoad();
  return page;
}

test('大厅可直接进入幸运轮盘，无昵称也不触发 WebSocket 建房', () => {
  const lobby = instantiate(lobbyDef);
  lobby.onWheelTap();
  assert.equal(navigated, '/pages/wheel/wheel');
  assert.equal(lobby.data.nickname, '');
});

test('轮盘本机保存编辑内容，重新进入恢复，清空后可重新配置', () => {
  const page = freshWheel();
  page.onAddOption();
  const index = page.data.options.length - 1;
  page.onOptionInput({ currentTarget: { dataset: { index } }, detail: { value: '拉面' } });
  assert.equal(page.data.error, '');
  assert.equal(storage.party_wheel_options_v1.at(-1), '拉面');
  const reopened = instantiate(wheelDef);
  reopened.onLoad();
  assert.equal(reopened.data.options.at(-1).text, '拉面');
  reopened.onRemoveOption({ currentTarget: { dataset: { index } } });
  assert.equal(reopened.data.options.length, 4);
  reopened.onClearOptions();
  assert.equal(reopened.data.options.length, 2);
  assert.ok(reopened.data.error);
  assert.deepEqual(storage.party_wheel_options_v1, ['', '']);
});

test('轮盘选中后禁止重复旋转和编辑，结束显示同一个结果及对应指针', () => {
  const page = freshWheel();
  page.animateSpin = () => {}; // 无需等待动画，直接验收预先选定的结果。
  const originalRandom = Math.random;
  Math.random = () => 2 / space;
  try {
    page.onSpin();
    const first = page.spin;
    assert.equal(first.index, 2);
    page.onSpin();
    assert.equal(page.spin, first);
    page.onAddOption();
    assert.equal(page.data.options.length, 4);
    page.onHide(); // 后台切换时完成已选择的结果，不重新随机
    assert.equal(page.data.spinning, false);
    assert.equal(page.data.selectedIndex, 2);
    assert.equal(page.data.selected, '日料');
    assert.equal(pointerIndex(page.rotation, 4), 2);
    page.onUnload();
  } finally {
    Math.random = originalRandom;
  }
});

test('轮盘 2D 画布按设备像素比绘制且未加载时也可以选择', () => {
  const page = freshWheel();
  const fake = fakeContext();
  fakeCanvas = { getContext() { return fake.ctx; } };
  page.onReady();
  assert.equal(fakeCanvas.width, 600);
  assert.equal(fakeCanvas.height, 600);
  assert.equal(fake.text.length, 4);
  const fallback = freshWheel();
  fakeCanvas = null;
  fallback.onReady();
  assert.equal(fallback.data.canvasUnavailable, true);
  fallback.animateSpin = () => {};
  fallback.onSpin();
  fallback.completeSpin();
  assert.ok(fallback.data.selected);
});
