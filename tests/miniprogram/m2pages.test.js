// M2 页面逻辑测试：真心话大冒险页 + 狼人杀助手页（Node 18+，模拟微信环境）。
// 运行：node --test tests/miniprogram/m2pages.test.js

const test = require('node:test');
const assert = require('node:assert/strict');

const toasts = [];
const sent = [];

global.wx = {
  showToast(options) {
    toasts.push(options.title);
  },
  showModal(options) {
    if (options && options.success) options.success({ confirm: true, cancel: false });
  },
  getStorageSync() {
    return undefined;
  },
  setStorageSync() {},
  removeStorageSync() {},
  connectSocket() {
    throw new Error('测试中不应真正建立连接');
  },
  navigateTo() {},
  redirectTo() {},
  reLaunch() {},
  navigateBack() {},
  setClipboardData() {},
};

const appStub = {
  globalData: { nickname: '', session: null },
  clearSession() {},
  saveNickname() {},
  saveSession(session) {
    this.globalData.session = session;
  },
};
global.getApp = () => appStub;

let capturedPage = null;
global.Page = (definition) => {
  capturedPage = definition;
};

const ws = require('../../miniprogram/utils/ws');
ws.send = (type, payload) => {
  sent.push({ type, payload });
  return Promise.resolve();
};

require('../../miniprogram/pages/truth/truth.js');
const truthDef = capturedPage;
require('../../miniprogram/pages/werewolf/werewolf.js');
const werewolfDef = capturedPage;
require('../../miniprogram/pages/lobby/lobby.js');
const lobbyDef = capturedPage;

function instantiate(definition) {
  const page = Object.create(definition);
  page.data = JSON.parse(JSON.stringify(definition.data));
  page.setData = function setData(patch) {
    Object.assign(this.data, patch);
  };
  return page;
}

function reset() {
  toasts.length = 0;
  sent.length = 0;
}

function makePlayers(count) {
  const players = [
    { playerId: 'host', nickname: '主持人', ready: true, online: true, isHost: true },
  ];
  for (let i = 1; i <= count; i += 1) {
    players.push({
      playerId: `p${i}`,
      nickname: `玩家${i}`,
      ready: true,
      online: true,
      isHost: false,
    });
  }
  return players;
}

function makeTruthState() {
  return {
    roomId: '123456',
    gameType: 'truth',
    phase: 'playing',
    hostId: 'host',
    players: makePlayers(2),
    game: {
      pack: 'family',
      packName: '家庭类',
      packs: [
        { key: 'mixed', name: '混合类', truth: 410, dare: 410, total: 820 },
        { key: 'family', name: '家庭类', truth: 60, dare: 60, total: 120 },
        { key: 'classmate', name: '同学聚会类', truth: 60, dare: 60, total: 120 },
        { key: 'friends', name: '好友爽玩类', truth: 60, dare: 60, total: 120 },
        { key: 'crush', name: '暧昧类', truth: 60, dare: 60, total: 120 },
        { key: 'icebreaker', name: '破冰新人类', truth: 60, dare: 60, total: 120 },
        { key: 'workplace', name: '职场同事类', truth: 60, dare: 60, total: 120 },
        { key: 'couple', name: '情侣类', truth: 25, dare: 25, total: 50 },
        { key: 'holiday', name: '节日聚会类', truth: 25, dare: 25, total: 50 },
      ],
      counts: {
        truth: { kind: 'truth', kindName: '真心话', total: 60, remaining: 58 },
        dare: { kind: 'dare', kindName: '大冒险', total: 60, remaining: 60 },
      },
      current: {
        id: 'q5',
        kind: 'dare',
        kindName: '大冒险',
        category: 'family',
        categoryName: '家庭类',
        text: '唱一句你最近常听的歌。',
        custom: false,
        byPlayerId: 'p1',
      },
      history: [
        { kind: 'truth', text: '真心话一', byPlayerId: 'host' },
        { kind: 'dare', text: '唱一句你最近常听的歌。', byPlayerId: 'p1' },
      ],
      historyCount: 2,
      customCount: 1,
    },
    you: { playerId: 'p1', isHost: false, token: 'tok' },
  };
}

function makeWerewolfGame(overrides) {
  const roles = [
    { playerId: 'p1', role: 'werewolf', roleName: '狼人' },
    { playerId: 'p2', role: 'werewolf', roleName: '狼人' },
    { playerId: 'p3', role: 'seer', roleName: '预言家' },
    { playerId: 'p4', role: 'witch', roleName: '女巫' },
    { playerId: 'p5', role: 'villager', roleName: '平民' },
    { playerId: 'p6', role: 'villager', roleName: '平民' },
  ];
  return Object.assign(
    {
      boardSize: 6,
      phase: 'night',
      phaseName: '夜晚',
      round: 1,
      winner: null,
      winnerName: null,
      eliminated: [],
      lastEliminated: null,
      rolePlayers: ['p1', 'p2', 'p3', 'p4', 'p5', 'p6'],
      aliveIds: ['p1', 'p2', 'p3', 'p4', 'p5', 'p6'],
      timer: null,
      yourRole: null,
      yourRoleName: null,
      yourRoleHint: null,
    },
    overrides || {}
  );
}

function makeWerewolfState(isHost, gameOverrides) {
  const players = makePlayers(6);
  const game = makeWerewolfGame(gameOverrides);
  if (isHost) {
    game.roles = [
      { playerId: 'p1', role: 'werewolf', roleName: '狼人' },
      { playerId: 'p2', role: 'werewolf', roleName: '狼人' },
      { playerId: 'p3', role: 'seer', roleName: '预言家' },
      { playerId: 'p4', role: 'witch', roleName: '女巫' },
      { playerId: 'p5', role: 'villager', roleName: '平民' },
      { playerId: 'p6', role: 'villager', roleName: '平民' },
    ];
  } else {
    game.yourRole = 'seer';
    game.yourRoleName = '预言家';
    game.yourRoleHint = '每晚可以查验一名玩家的身份';
  }
  return {
    roomId: '654321',
    gameType: 'werewolf',
    phase: game.phase,
    hostId: 'host',
    players,
    game,
    you: isHost
      ? { playerId: 'host', isHost: true, token: 'tok-host' }
      : { playerId: 'p3', isHost: false, token: 'tok-p3' },
  };
}

// ---------- 真心话大冒险页 ----------

test('truth.applyState 渲染当前卡片、剩余数量与历史记录', () => {
  const page = instantiate(truthDef);
  page.roomId = '123456';
  page.applyState(makeTruthState());

  assert.equal(page.data.current.kindName, '大冒险');
  assert.equal(page.data.current.text, '唱一句你最近常听的歌。');
  assert.equal(page.data.current.byName, '玩家1');
  assert.equal(page.data.current.categoryName, '家庭类');
  assert.equal(page.data.pack, 'family');
  assert.equal(page.data.packName, '家庭类');
  assert.equal(page.data.packs.length, 9);
  assert.equal(page.data.packs[1].total, 120);
  assert.equal(page.data.packs[8].name, '节日聚会类');
  assert.equal(page.data.counts.truth.remaining, 58);
  assert.equal(page.data.counts.dare.total, 60);
  assert.equal(page.data.historyView.length, 2);
  assert.equal(page.data.historyView[0].text, '唱一句你最近常听的歌。', '最新的题排在最前');
  assert.equal(page.data.historyView[0].byName, '玩家1');
  assert.equal(new Set(page.data.historyView.map((item) => item.key)).size, 2);
  assert.equal(page.data.customCount, 1);
  assert.equal(page.data.sending, false);
});

test('truth 抽卡按钮发送正确的 draw 动作', () => {
  reset();
  const page = instantiate(truthDef);
  page.onDrawTruth();
  page.data.sending = false;
  page.onDrawDare();
  page.data.sending = false;
  page.onDrawRandom();

  assert.deepEqual(sent, [
    { type: 'game.action', payload: { action: 'draw', kind: 'truth' } },
    { type: 'game.action', payload: { action: 'draw', kind: 'dare' } },
    { type: 'game.action', payload: { action: 'draw', kind: 'any' } },
  ]);
});

test('truth 自定义题目校验长度并按当前类型提交', () => {
  reset();
  const page = instantiate(truthDef);
  page.setData({ customKind: 'dare', customText: '短' });
  page.onAddCustom();
  assert.deepEqual(toasts, ['题目需要 2~60 个字']);
  assert.equal(sent.length, 0);

  reset();
  page.setData({ customKind: 'dare', customText: '学猫叫三声' });
  page.onAddCustom();
  assert.deepEqual(sent, [
    { type: 'game.action', payload: { action: 'add', kind: 'dare', text: '学猫叫三声' } },
  ]);
  assert.equal(page.data.customText, '');
});

test('truth 服务端错误提示一次并复位 sending', () => {
  reset();
  const page = instantiate(truthDef);
  page.setData({ sending: true });
  page.handleMessage({
    type: 'error',
    seq: 2,
    payload: { code: 'NO_QUESTIONS', message: '该类型暂无可抽的题目' },
  });
  assert.deepEqual(toasts, ['该类型暂无可抽的题目']);
  assert.equal(page.data.sending, false);
});

// ---------- 狼人杀助手页 ----------

test('werewolf 玩家视角只显示自己的身份，不出现全场身份', () => {
  const page = instantiate(werewolfDef);
  page.roomId = '654321';
  page.applyState(makeWerewolfState(false));

  assert.equal(page.data.isHost, false);
  assert.equal(page.data.yourRoleName, '预言家');
  assert.equal(page.data.yourRoleHint, '每晚可以查验一名玩家的身份');
  assert.equal(page.data.roleView.length, 0, '玩家不应拿到全场身份列表');
  assert.equal(page.data.canNext, false);
  assert.equal(page.data.canVote, false);
  assert.equal(page.data.boardSize, 6);
  assert.equal(page.data.phaseName, '夜晚');
});

test('werewolf 主持人视角看到全场身份与阶段控制', () => {
  const page = instantiate(werewolfDef);
  page.roomId = '654321';
  page.applyState(makeWerewolfState(true));

  assert.equal(page.data.isHost, true);
  assert.equal(page.data.roleView.length, 6);
  assert.equal(page.data.roleView[0].nickname, '玩家1');
  assert.equal(page.data.roleView[0].roleName, '狼人');
  assert.equal(page.data.aliveCount, 6);
  assert.equal(page.data.canNext, true);
  assert.equal(page.data.nextLabel, '进入白天发言');
  assert.equal(page.data.canVote, false);
  assert.equal(page.data.yourRoleName, '');

  // 白天：下一步是进入投票
  page.applyState(makeWerewolfState(true, { phase: 'day', phaseName: '白天发言' }));
  assert.equal(page.data.nextLabel, '进入投票');

  // 投票阶段：展示放逐按钮，不再有“下一步”
  page.applyState(makeWerewolfState(true, { phase: 'voting', phaseName: '投票' }));
  assert.equal(page.data.canVote, true);
  assert.equal(page.data.canNext, false);
});

test('werewolf 出局玩家保留身份并从存活列表移除', () => {
  const page = instantiate(werewolfDef);
  page.roomId = '654321';
  page.applyState(
    makeWerewolfState(true, {
      phase: 'night',
      eliminated: ['p1'],
      aliveIds: ['p2', 'p3', 'p4', 'p5', 'p6'],
      round: 2,
    })
  );
  assert.equal(page.data.round, 2);
  assert.equal(page.data.aliveCount, 5);
  assert.equal(page.data.eliminatedView.length, 1);
  assert.equal(page.data.eliminatedView[0].name, '玩家1');
  assert.equal(page.data.roleView[0].alive, false);
  assert.equal(page.data.roleView[1].alive, true);
});

test('werewolf 倒计时按服务端剩余毫秒渲染（运行 / 暂停 / 时间到）', () => {
  const page = instantiate(werewolfDef);
  const now = Date.now();

  page.timer = { running: true, totalSeconds: 60, endsAt: now + 15000, remainingMs: 60000 };
  page.serverOffset = 0;
  page.refreshTimer();
  assert.equal(page.data.timerHasValue, true);
  assert.equal(page.data.timerText, '00:15');
  assert.equal(page.data.timerRunning, true);

  page.timer = { running: false, totalSeconds: 60, endsAt: null, remainingMs: 45000 };
  page.refreshTimer();
  assert.equal(page.data.timerText, '00:45');
  assert.equal(page.data.timerRunning, false);

  page.timer = { running: true, totalSeconds: 60, endsAt: now - 1000, remainingMs: 0 };
  page.refreshTimer();
  assert.equal(page.data.timerText, '时间到');
  assert.equal(page.data.timerRunning, false);

  page.timer = null;
  page.refreshTimer();
  assert.equal(page.data.timerHasValue, false);
});

test('werewolf 主持人操作发送正确的动作', () => {
  reset();
  const page = instantiate(werewolfDef);
  page.roomId = '654321';
  page.applyState(
    makeWerewolfState(true, {
      phase: 'voting',
      phaseName: '投票',
      timer: { running: true, totalSeconds: 90, endsAt: Date.now() + 90000, remainingMs: 90000, serverNow: Date.now() },
    })
  );

  page.onTimerPreset({ currentTarget: { dataset: { seconds: 90 } } });
  page.data.sending = false;
  page.onTimerPause();
  page.data.sending = false;
  page.onTimerResume();
  page.data.sending = false;
  page.onTimerClear();
  page.data.sending = false;
  page.onVoteOut({ currentTarget: { dataset: { id: 'p2' } } });
  page.data.sending = false;
  page.onVoteNoOne();
  page.data.sending = false;
  page.onNextPhase();

  assert.deepEqual(sent, [
    { type: 'game.action', payload: { action: 'timer.start', seconds: 90 } },
    { type: 'game.action', payload: { action: 'timer.pause' } },
    { type: 'game.action', payload: { action: 'timer.resume' } },
    { type: 'game.action', payload: { action: 'timer.clear' } },
    { type: 'game.action', payload: { action: 'vote.result', targetId: 'p2' } },
    { type: 'game.action', payload: { action: 'vote.result', targetId: null } },
    { type: 'game.action', payload: { action: 'phase.next' } },
  ]);
});

test('werewolf 结算阶段显示胜方并隐藏流程控制', () => {
  const page = instantiate(werewolfDef);
  page.roomId = '654321';
  page.applyState(
    makeWerewolfState(true, {
      phase: 'finished',
      phaseName: '结算',
      winner: 'villager',
      winnerName: '好人阵营获胜',
    })
  );
  assert.equal(page.data.winner, 'villager');
  assert.equal(page.data.winnerName, '好人阵营获胜');
  assert.equal(page.data.canNext, false);
  assert.equal(page.data.canVote, false);
});

test('truth 房主可切换题库，非房主只提示不发送', () => {
  reset();
  const page = instantiate(truthDef);
  page.roomId = '123456';
  page.applyState(makeTruthState());

  // 非房主：提示且不发送
  page.onSwitchPack({ currentTarget: { dataset: { key: 'crush' } } });
  assert.deepEqual(toasts, ['只有房主可以切换题库']);
  assert.equal(sent.length, 0);

  // 房主：确认后发送 game.start + category
  const hostState = makeTruthState();
  hostState.you.isHost = true;
  page.applyState(hostState);
  page.onSwitchPack({ currentTarget: { dataset: { key: 'crush' } } });
  assert.deepEqual(sent, [{ type: 'game.start', payload: { category: 'crush' } }]);

  // 点击当前分类不重复发送
  reset();
  page.data.sending = false;
  page.onSwitchPack({ currentTarget: { dataset: { key: 'family' } } });
  assert.equal(sent.length, 0);
});

test('lobby 创建真心话房间不选择分类，进入游戏后再选', async () => {
  reset();
  const originalConnect = ws.connect;
  const originalRequest = ws.request;
  ws.connect = async () => {};
  ws.request = async (type, payload) => {
    sent.push({ type, payload });
    return { roomId: '123456', you: { playerId: 'host', token: 'tok' } };
  };
  try {
    const page = instantiate(lobbyDef);
    page.setData({ nickname: '房主', gameType: 'truth' });
    await page.onCreateTap();
    page.setData({ gameType: 'bomb' });
    await page.onCreateTap();
  } finally {
    ws.connect = originalConnect;
    ws.request = originalRequest;
  }
  assert.deepEqual(sent, [
    { type: 'room.create', payload: { nickname: '房主', gameType: 'truth' } },
    { type: 'room.create', payload: { nickname: '房主', gameType: 'bomb' } },
  ]);
});

test('truth / werewolf 断线时解除发送锁定', () => {
  for (const definition of [truthDef, werewolfDef]) {
    const page = instantiate(definition);
    page.data.sending = true;
    page.handleMessage({ type: 'ws.close' });
    assert.equal(page.data.sending, false);
  }
});

test('参与发牌的房主只显示自己的身份，自由模式默认收起辅助流程', () => {
  const page = instantiate(werewolfDef);
  page.roomId = '654321';
  page.applyState(makeWerewolfState(true, {
    mode: 'custom', hostParticipates: true, canSeeAll: false,
    yourRole: 'custom_1', yourRoleName: '猎人', yourRoleHint: '按约定规则进行',
  }));
  assert.equal(page.data.yourRoleName, '猎人');
  assert.equal(page.data.canSeeAll, false);
  assert.equal(page.data.roleView.length, 0);
  assert.equal(page.data.showFlow, false);
  page.onToggleFlow();
  assert.equal(page.data.showFlow, true);
});

test('自由发牌允许房主结束或收回身份并重新配置', () => {
  reset();
  const page = instantiate(werewolfDef);
  page.roomId = '654321';
  page.onFinishTap();
  page.data.sending = false;
  page.onResetTap();
  assert.deepEqual(sent, [
    { type: 'game.action', payload: { action: 'round.finish' } },
    { type: 'game.action', payload: { action: 'round.reset' } },
  ]);
  let back = 0;
  page.onBackTap = () => { back += 1; };
  page.applyState({ phase: 'waiting' });
  assert.equal(back, 1);
  assert.equal(page.data.yourRoleName, '');
});

test('九个题库在对局内由房主选择，首次切换无需清空确认', () => {
  const lobby = instantiate(lobbyDef);
  assert.equal(lobby.data.truthPacks, undefined);
  reset();
  const page = instantiate(truthDef);
  const state = makeTruthState();
  state.you.isHost = true;
  state.game.historyCount = 0;
  state.game.customCount = 0;
  page.roomId = state.roomId;
  page.applyState(state);
  assert.equal(page.data.packs.length, 9);
  for (const key of ['icebreaker', 'workplace', 'couple', 'holiday']) {
    page.applyState(state);
    page.onSwitchPack({ currentTarget: { dataset: { key } } });
  }
  assert.deepEqual(sent, ['icebreaker','workplace','couple','holiday'].map(category => ({type:'game.start',payload:{category}})));
});
