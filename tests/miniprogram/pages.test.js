// 小程序页面逻辑测试（Node 18+，用假的 Page / wx / getApp 模拟微信环境）。
// 运行：node --test tests/miniprogram/pages.test.js

const test = require('node:test');
const assert = require('node:assert/strict');

const toasts = [];
const navigations = [];
const storage = {};

global.wx = {
  showToast(options) {
    toasts.push(options.title);
  },
  getStorageSync(key) {
    return storage[key];
  },
  setStorageSync(key, value) {
    storage[key] = value;
  },
  removeStorageSync(key) {
    delete storage[key];
  },
  connectSocket() {
    throw new Error('测试中不应真正建立连接');
  },
  navigateTo(options) {
    navigations.push(options.url);
  },
  redirectTo() {},
  reLaunch() {},
  navigateBack() {},
  setClipboardData() {},
  showModal() {},
};

const appStub = {
  globalData: { nickname: '', session: null },
  clearSession() {
    this.globalData.session = null;
  },
};
global.getApp = () => appStub;

let capturedPage = null;
global.Page = (definition) => {
  capturedPage = definition;
};

const ws = require('../../miniprogram/utils/ws');

require('../../miniprogram/pages/bomb/bomb.js');
const bombDef = capturedPage;

require('../../miniprogram/pages/room/room.js');
const roomDef = capturedPage;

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
  navigations.length = 0;
}

function makeState(overrides) {
  return Object.assign(
    {
      roomId: '123456',
      gameType: 'bomb',
      phase: 'waiting',
      hostId: 'p_host',
      players: [
        { playerId: 'p_host', nickname: '房主', ready: true, online: true, isHost: true },
        { playerId: 'p_guest', nickname: '小明', ready: false, online: true, isHost: false },
      ],
      game: null,
      you: { playerId: 'p_guest', isHost: false, token: 'tok' },
    },
    overrides || {}
  );
}

test('bomb.onGuessInput 保留原始输入（不吞掉小数点和负号）', () => {
  const page = instantiate(bombDef);
  page.onGuessInput({ detail: { value: '1.5' } });
  assert.equal(page.data.guessInput, '1.5');
  page.onGuessInput({ detail: { value: '-3' } });
  assert.equal(page.data.guessInput, '-3');
  page.onGuessInput({ detail: { value: '123456' } });
  assert.equal(page.data.guessInput, '123456'); // 不静默截断越界数字
});

test('bomb.onGuessTap 提交小数时报“请输入一个整数”且不发送请求', () => {
  reset();
  const page = instantiate(bombDef);
  page.data.isMyTurn = true;
  page.data.low = 1;
  page.data.high = 100;
  page.data.guessInput = '1.5';

  let sentCount = 0;
  const originalSend = ws.send;
  ws.send = () => {
    sentCount += 1;
    return Promise.resolve();
  };
  try {
    page.onGuessTap();
  } finally {
    ws.send = originalSend;
  }

  assert.deepEqual(toasts, ['请输入一个整数']);
  assert.equal(sentCount, 0);
  assert.equal(page.data.sending, false);
});

test('bomb.onGuessTap 提交合法整数时发送 game.action 并清空输入', () => {
  reset();
  const page = instantiate(bombDef);
  page.data.isMyTurn = true;
  page.data.low = 1;
  page.data.high = 100;
  page.data.guessInput = '50';

  const calls = [];
  const originalSend = ws.send;
  ws.send = (type, payload) => {
    calls.push({ type, payload });
    return Promise.resolve();
  };
  try {
    page.onGuessTap();
  } finally {
    ws.send = originalSend;
  }

  assert.equal(calls.length, 1);
  assert.deepEqual(calls[0], { type: 'game.action', payload: { action: 'guess', number: 50 } });
  assert.equal(page.data.guessInput, '');
  assert.equal(page.data.sending, true);
  assert.deepEqual(toasts, []);
});

test('bomb.applyState 为猜测记录生成稳定唯一的 key', () => {
  const page = instantiate(bombDef);
  const state = makeState({
    phase: 'playing',
    game: {
      low: 26,
      high: 100,
      bomb: null,
      currentPlayerId: 'p_guest',
      turnCount: 2,
      lastGuess: { playerId: 'p_guest', number: 75, result: 'safe' },
      loserId: null,
      winnerIds: [],
      history: [
        { playerId: 'p_host', number: 25 },
        { playerId: 'p_guest', number: 75 },
      ],
    },
  });

  page.applyState(state);

  const keys = page.data.historyView.map((item) => item.key);
  assert.equal(keys.length, 2);
  assert.equal(new Set(keys).size, 2);
  assert.equal(page.data.historyView[0].playerName, '房主');
  assert.equal(page.data.historyView[1].isMe, true);
  assert.equal(page.data.isMyTurn, true);
  assert.equal(page.data.low, 26);
});

test('bomb.handleMessage 收到 error 时提示一次并复位 sending', () => {
  reset();
  const page = instantiate(bombDef);
  page.data.sending = true;
  page.handleMessage({
    type: 'error',
    seq: 3,
    payload: { code: 'OUT_OF_RANGE', message: '请输入 1 到 100 之间的数字' },
  });
  assert.deepEqual(toasts, ['请输入 1 到 100 之间的数字']);
  assert.equal(page.data.sending, false);
});

test('room.applyState 正确计算 canStart（房主 + 全员准备）', () => {
  const hostPage = instantiate(roomDef);
  hostPage.roomId = '123456';
  hostPage.lastPhase = '';
  hostPage.applyState(
    makeState({ you: { playerId: 'p_host', isHost: true, token: 'tok-host' } })
  );
  assert.equal(hostPage.data.canStart, false, '客人未准备时不能开始');

  hostPage.applyState(
    makeState({
      you: { playerId: 'p_host', isHost: true, token: 'tok-host' },
      players: [
        { playerId: 'p_host', nickname: '房主', ready: true, online: true, isHost: true },
        { playerId: 'p_guest', nickname: '小明', ready: true, online: true, isHost: false },
      ],
    })
  );
  assert.equal(hostPage.data.canStart, true);

  const guestPage = instantiate(roomDef);
  guestPage.roomId = '123456';
  guestPage.lastPhase = '';
  guestPage.applyState(
    makeState({
      players: [
        { playerId: 'p_host', nickname: '房主', ready: true, online: true, isHost: true },
        { playerId: 'p_guest', nickname: '小明', ready: true, online: true, isHost: false },
      ],
    })
  );
  assert.equal(guestPage.data.canStart, false, '非房主不能开始');
  assert.equal(guestPage.data.myReady, true);
});

test('room.onShow 重连请求携带 expectRoomId，服务端业务错误不重复 toast', async () => {
  reset();
  appStub.globalData.session = {
    roomId: '123456',
    playerId: 'p_guest',
    token: 'tok',
    nickname: '小明',
  };
  const page = instantiate(roomDef);
  page.roomId = '123456';
  page.lastPhase = '';
  page.navigating = false;

  const captured = [];
  const original = {
    onMessage: ws.onMessage,
    connect: ws.connect,
    getLatestState: ws.getLatestState,
    request: ws.request,
  };
  ws.onMessage = () => () => {};
  ws.connect = async () => {};
  ws.getLatestState = () => null;
  ws.request = async (...args) => {
    captured.push(args);
    const error = new Error('房间人数已满');
    error.code = 'ROOM_FULL';
    throw error;
  };

  try {
    await page.onShow();
  } finally {
    ws.onMessage = original.onMessage;
    ws.connect = original.connect;
    ws.getLatestState = original.getLatestState;
    ws.request = original.request;
  }

  assert.equal(captured.length, 1);
  assert.equal(captured[0][0], 'room.join');
  assert.equal(captured[0][2].expectRoomId, '123456');
  // 业务错误已由 handleMessage 负责提示，这里不应再弹一次
  assert.deepEqual(toasts, []);
});

test('room.onToggleReady 房主不发送、客人发送 player.ready', () => {
  reset();
  const calls = [];
  const originalSend = ws.send;
  ws.send = (type, payload) => {
    calls.push({ type, payload });
    return Promise.resolve();
  };
  try {
    const hostPage = instantiate(roomDef);
    hostPage.data.isHost = true;
    hostPage.onToggleReady();
    assert.equal(calls.length, 0);

    const guestPage = instantiate(roomDef);
    guestPage.data.isHost = false;
    guestPage.data.myReady = false;
    guestPage.onToggleReady();
    assert.deepEqual(calls, [{ type: 'player.ready', payload: { ready: true } }]);
  } finally {
    ws.send = originalSend;
  }
});

test('room.applyState 同步房间号，复制和分享使用正确的房间号', () => {
  const page = instantiate(roomDef);
  page.roomId = '123456';
  page.applyState(makeState());
  let copied = '';
  const original = wx.setClipboardData;
  wx.setClipboardData = (options) => { copied = options.data; };
  try {
    page.onCopyRoomId();
  } finally {
    wx.setClipboardData = original;
  }
  assert.equal(copied, '123456');
  assert.equal(page.onShareAppMessage().path, '/pages/room/room?roomId=123456');
});

test('狼人杀自由发牌校验身份牌总数并发送自定义牌堆', () => {
  const page = instantiate(roomDef);
  page.onLoad({ roomId: '123456' });
  const state = makeState({
    gameType: 'werewolf',
    you: { playerId: 'p_host', isHost: true, token: 't' },
  });
  state.players[1].ready = true;
  page.applyState(state);
  assert.equal(page.data.roleMode, 'custom');
  assert.equal(page.data.roleTarget, 1);
  assert.equal(page.data.canStart, false);
  page.onHostParticipates({ detail: { value: true } });
  assert.equal(page.data.roleTarget, 2);
  assert.equal(page.data.canStart, true);
  page.onRoleInput({ currentTarget: { dataset: { index: 0, field: 'name' } }, detail: { value: '猎人' } });
  page.onRoleInput({ currentTarget: { dataset: { index: 1, field: 'name' } }, detail: { value: '守卫' } });
  const sent = [];
  const original = ws.send;
  ws.send = (type, payload) => { sent.push({ type, payload }); return Promise.resolve(); };
  try { page.onStartTap(); } finally { ws.send = original; }
  assert.deepEqual(sent, [{ type: 'game.start', payload: { hostParticipates: true, roleConfig: [{ name: '猎人', count: 1 }, { name: '守卫', count: 1 }] } }]);
});

test('狼人杀角色支持添加、删除、模板与重复名称校验', () => {
  const page = instantiate(roomDef);
  page.onLoad({ roomId: '123456' });
  page.applyState(makeState({
    gameType: 'werewolf',
    you: { playerId: 'p_host', isHost: true, token: 't' },
  }));
  page.onAddRole();
  assert.equal(page.data.roleRows.length, 3);
  page.onRemoveRole({ currentTarget: { dataset: { index: 2 } } });
  assert.equal(page.data.roleRows.length, 2);
  page.onRolePreset({ currentTarget: { dataset: { size: 8 } } });
  assert.equal(page.data.roleTotal, 8);
  page.onRoleInput({ currentTarget: { dataset: { index: 1, field: 'name' } }, detail: { value: '狼人' } });
  assert.match(page.data.roleError, /相同身份/);
  page.onRoleModeTap({ currentTarget: { dataset: { mode: 'classic' } } });
  assert.match(page.data.roleError, /经典规则/);
});

test('room 数字炸弹房主可自定义合法整数区间，错误区间禁止开始', () => {
  const page = instantiate(roomDef);
  page.onLoad({ roomId: '123456' });
  const state = makeState({ you: { playerId: 'p_host', isHost: true, token: 't' } });
  state.players[1].ready = true;
  page.applyState(state);
  assert.equal(page.data.canStart, true);
  page.onBombRangeInput({ currentTarget: { dataset: { field: 'low' } }, detail: { value: '-20' } });
  page.onBombRangeInput({ currentTarget: { dataset: { field: 'high' } }, detail: { value: '1500' } });
  assert.equal(page.data.canStart, true);
  page.onBombRangeInput({ currentTarget: { dataset: { field: 'high' } }, detail: { value: '-21' } });
  assert.equal(page.data.canStart, false);
  page.onBombRangeInput({ currentTarget: { dataset: { field: 'high' } }, detail: { value: '1.5' } });
  assert.equal(page.data.canStart, false);
  page.onBombRangeInput({ currentTarget: { dataset: { field: 'high' } }, detail: { value: '1500' } });
  page.applyState(state);
  assert.equal(page.data.bombLow, '-20', '房间广播不覆盖房主的编辑');
  const sent = [];
  const original = ws.send;
  ws.send = (type, payload) => { sent.push({ type, payload }); return Promise.resolve(); };
  try { page.onStartTap(); } finally { ws.send = original; }
  assert.deepEqual(sent, [{ type: 'game.start', payload: { low: -20, high: 1500, truthDare: false } }]);
});

test('bomb 重开界面沿用原始区间，允许修改且广播不覆盖编辑', () => {
  const page = instantiate(bombDef);
  const state = makeState({
    phase: 'finished',
    game: { low: -2, high: 30, initialLow: -20, initialHigh: 1000, bomb: 0 },
    you: { playerId: 'p_host', isHost: true, token: 't' },
  });
  page.applyState(state);
  assert.equal(page.data.restartLow, '-20');
  assert.equal(page.data.restartHigh, '1000');
  page.onRestartRangeInput({ currentTarget: { dataset: { field: 'low' } }, detail: { value: '-5' } });
  page.applyState(state);
  assert.equal(page.data.restartLow, '-5');
  const sent = [];
  const original = ws.send;
  ws.send = (type, payload) => { sent.push({ type, payload }); return Promise.resolve(); };
  try { page.onRestartTap(); } finally { ws.send = original; }
  assert.deepEqual(sent, [{ type: 'game.start', payload: { low: -5, high: 1000, truthDare: false } }]);
});

test('bomb 接受负整数猜测，不接受小数伪装、科学计数法或越界长数字', () => {
  reset();
  const page = instantiate(bombDef);
  page.data.isMyTurn = true;
  page.data.low = -9999;
  page.data.high = 9999;
  const sent = [];
  const original = ws.send;
  ws.send = (type, payload) => { sent.push({ type, payload }); return Promise.resolve(); };
  try {
    for (const value of ['1.0', '1e2', '99999', '-10000']) {
      page.onGuessInput({ detail: { value } });
      page.onGuessTap();
    }
    assert.equal(sent.length, 0);
    page.onGuessInput({ detail: { value: '-9999' } });
    page.onGuessTap();
    assert.deepEqual(sent, [{ type: 'game.action', payload: { action: 'guess', number: -9999 } }]);
  } finally {
    ws.send = original;
  }
});

test('数字炸弹联动只有猜中者能选择，允许跳过，房主可随时关闭联动', () => {
  const page = instantiate(bombDef);
  const state = makeState({ phase: 'finished', game: {
    bomb: 42, loserId: 'p_guest', truthDare: true, challenge: { playerId: 'p_guest', status: 'pending' }
  } });
  const sent = [];
  const original = ws.send;
  ws.send = (type, payload) => { sent.push({type, payload}); return Promise.resolve(); };
  try {
    page.applyState(state);
    assert.equal(page.data.canChooseChallenge, true);
    page.onChallengeChoose({currentTarget: {dataset: {kind: 'skip'}}});
    assert.deepEqual(sent, [{type: 'game.action', payload: {action: 'challenge.choose', kind: 'skip'}}]);
    page.applyState({...state, you: {playerId: 'p_host', isHost: true}});
    assert.equal(page.data.canChooseChallenge, false);
    page.onChallengeChoose({currentTarget: {dataset: {kind: 'dare'}}});
    assert.equal(sent.length, 1);
    page.onTruthToggle({detail: {value: false}});
    assert.deepEqual(sent[1], {type: 'game.action', payload: {action: 'challenge.toggle', enabled: false}});
    page.applyState({...state, game:{...state.game,truthDare:false}, you:{playerId:'p_host',isHost:true}});
    page.onRestartTap();
    assert.equal(sent[2].payload.truthDare, false);
  } finally { ws.send = original; }
});

test('房主在数字炸弹房间选择开启联动', () => {
  const page = instantiate(roomDef);
  page.roomId = '123456';
  const s = makeState({you:{playerId:'p_host',isHost:true}});
  s.players[1].ready = true;
  page.applyState(s);
  page.onBombTruthToggle({detail:{value:true}});
  const original = ws.send;
  let sent;
  ws.send = (type, payload) => { sent = payload; return Promise.resolve(); };
  try { page.onStartTap(); assert.equal(sent.truthDare, true); }
  finally { ws.send = original; }
});

test('斗地主只有三人准备才可开始，进入正确页面', () => {
  const page = instantiate(roomDef);
  page.roomId = '123456';
  const s = makeState({gameType:'doudizhu', you:{playerId:'p_host',isHost:true}});
  s.players[1].ready = true;
  page.applyState(s);
  assert.equal(page.data.canStart,false);
  s.players.push({playerId:'p3',nickname:'第三人',ready:true,online:true});
  page.applyState(s);
  assert.equal(page.data.canStart,true);
});

require('../../miniprogram/pages/doudizhu/doudizhu.js');
const cardsDef = capturedPage;
test('斗地主页面选牌并发送手牌 ID，不允许非本回合操作', () => {
  const page = instantiate(cardsDef);
  const state = makeState({gameType:'doudizhu',phase:'playing',game:{stage:'cards',currentPlayerId:'p_guest',myHand:[0,53],handCounts:{p_host:17,p_guest:2},landlordId:'p_host'}});
  page.applyState(state);
  assert.equal(page.data.hand[1].label,'大王');
  page.onCardTap({currentTarget:{dataset:{id:53}}});
  const original = ws.send;
  let sent;
  ws.send = (type, payload) => { sent = payload; return Promise.resolve(); };
  try {
    page.onPlay();
    assert.deepEqual(sent,{action:'play',cards:[53]});
    page.applyState({...state, game:{...state.game,currentPlayerId:'p_host'}});
    assert.deepEqual(page.data.selectedIds,[]);
  } finally { ws.send = original; }
});

test('数字炸弹游戏中启用联动仅房主发送，关闭时败方不能抽题', () => {
  const page = instantiate(bombDef);
  const state = makeState({phase:'playing', game:{truthDare:false}});
  const sent = [];
  const original = ws.send;
  ws.send = (type,payload) => { sent.push({type,payload}); return Promise.resolve(); };
  try {
    page.applyState(state);
    page.onTruthToggle({detail:{value:true}});
    assert.equal(sent.length,0);
    page.applyState({...state,you:{playerId:'p_host',isHost:true}});
    page.onTruthToggle({detail:{value:true}});
    assert.deepEqual(sent[0],{type:'game.action',payload:{action:'challenge.toggle',enabled:true}});
    page.applyState({...state,phase:'finished',game:{truthDare:false,challenge:{playerId:'p_guest',status:'pending'}}});
    assert.equal(page.data.canChooseChallenge,false);
  } finally { ws.send=original; }
});

test('斗地主房主可在开局前开启联动', () => {
  const page = instantiate(roomDef);
  page.roomId = '123456';
  const s = makeState({gameType:'doudizhu',you:{playerId:'p_host',isHost:true}});
  s.players[1].ready = true;
  s.players.push({playerId:'p3',nickname:'第三人',ready:true,online:true});
  page.applyState(s);
  const original=ws.send;
  let payload;
  ws.send=(type,p) => { payload=p; return Promise.resolve(); };
  try {
    page.onDoudizhuTruthToggle({detail:{value:true}});
    page.onStartTap();
    assert.deepEqual(payload,{truthDare:true,aiLevel:'hard'});
  } finally { ws.send=original; }
});

test('斗地主明牌、抢地主、超级加倍按钮与阶段同步', () => {
  const page=instantiate(cardsDef);
  const state=makeState({gameType:'doudizhu',phase:'playing',game:{stage:'bidding',currentPlayerId:'p_host',myHand:[0,53]}});
  const sent=[];
  const original=ws.send;
  const modal=wx.showModal;
  ws.send=(type,payload)=>{sent.push(payload);return Promise.resolve();};
  wx.showModal=options=>options.success({confirm:true});
  try {
    page.applyState(state);
    page.onReveal();
    assert.deepEqual(sent[0],{action:'reveal'});
    page.applyState({...state,game:{...state.game,stage:'robbing',currentPlayerId:'p_guest',candidateId:'p_host'}});
    page.onRob({currentTarget:{dataset:{rob:'yes'}}});
    assert.deepEqual(sent[1],{action:'rob',rob:true});
    page.applyState({...state,game:{...state.game,stage:'doubling',currentPlayerId:null,doubles:{}}});
    assert.equal(page.data.canDouble,true);
    page.onDouble({currentTarget:{dataset:{factor:4}}});
    assert.deepEqual(sent[2],{action:'double',factor:4});
    page.applyState({...state,game:{...state.game,stage:'doubling',doubles:{p_guest:4}}});
    page.onDouble({currentTarget:{dataset:{factor:2}}});
    assert.equal(page.data.canDouble,false);
    assert.equal(sent.length,3);
  } finally { ws.send=original; wx.showModal=modal; }
});

test('斗地主结算展示积分、明牌、春天与败方联动，重开保留服务端配置', () => {
  const page=instantiate(cardsDef);
  const state=makeState({gameType:'doudizhu',phase:'finished',game:{
    stage:'finished',winnerSide:'landlord',landlordId:'p_host',scores:{p_guest:-32,p_host:40},
    roundScores:{p_guest:-32,p_host:40},round:2,spring:'spring',baseScore:1,multiplier:4,
    multipliers:[{reason:'reveal',factor:2},{reason:'spring',factor:2}],
    doubles:{p_host:2,p_guest:4},revealedId:'p_host',revealedHand:[],truthDare:true,
    challenges:[{playerId:'p_guest',status:'pending'}]
  }});
  const sent=[];
  const original=ws.send;
  ws.send=(type,payload)=>{sent.push({type,payload});return Promise.resolve();};
  try {
    page.applyState(state);
    assert.equal(page.data.players[0].deltaText,'+40');
    assert.equal(page.data.players[1].score,-32);
    assert.equal(page.data.springText,'春天 ×2');
    assert.equal(page.data.canChooseChallenge,true);
    assert.equal(page.data.revealedName,'房主');
    page.onChallengeChoose({currentTarget:{dataset:{kind:'skip'}}});
    assert.deepEqual(sent[0],{type:'game.action',payload:{action:'challenge.choose',kind:'skip'}});
    page.applyState({...state,you:{playerId:'p_host',isHost:true}});
    assert.equal(page.data.canChooseChallenge,false);
    page.onTruthToggle({detail:{value:false}});
    assert.deepEqual(sent[1],{type:'game.action',payload:{action:'challenge.toggle',enabled:false}});
    page.applyState({...state,you:{playerId:'p_host',isHost:true},game:{...state.game,truthDare:false}});
    page.onRestart();
    assert.deepEqual(sent[2],{type:'game.start',payload:{}});
  } finally { ws.send=original; }
});

test('斗地主倒计时使用服务端剩余时间与快照接收时刻，缓存或同回合广播不重置', () => {
  const page=instantiate(cardsDef);
  const local=Date.now();
  const state=makeState({gameType:'doudizhu',phase:'playing',game:{
    stage:'bidding',currentPlayerId:'p_guest',turnId:'t1',deadlineAt:130000,serverNow:120000,myHand:[0,53]
  }});
  page.applyState(state,local-4000);
  assert.equal(page.data.secondsLeft,6);
  assert.equal(page.localDeadline,local+6000);
  page.applyState({...state,game:{...state.game,serverNow:125000}},local+2000);
  assert.equal(page.localDeadline,local+6000, '同回合不同广播不能延长倒计时');
  page.refreshClock(local+6001);
  assert.equal(page.data.secondsLeft,0);
  assert.equal(page.data.clockExpired,true);
  page.applyState({...state,game:{...state.game,turnId:'t2',deadlineAt:140000,serverNow:130000}},Date.now());
  assert.equal(page.data.secondsLeft,10);
  assert.equal(page.data.clockExpired,false);
  page.applyState({...state,phase:'finished',game:{stage:'finished',turnId:null,deadlineAt:null}});
  assert.equal(page.data.secondsLeft,null);
});

test('斗地主超时不由客户端发送动作，操作携带回合标识且过期禁用', () => {
  const page=instantiate(cardsDef);
  const state=makeState({gameType:'doudizhu',phase:'playing',game:{
    stage:'robbing',currentPlayerId:'p_guest',turnId:'rob1',deadlineAt:10000,serverNow:0
  }});
  const sent=[];
  const original=ws.send;
  ws.send=(type,payload)=>{sent.push(payload);return Promise.resolve();};
  try {
    page.applyState(state);
    page.onRob({currentTarget:{dataset:{rob:'yes'}}});
    assert.deepEqual(sent,[{action:'rob',rob:true,turnId:'rob1'}]);
    page.applyState(state);
    page.refreshClock(page.localDeadline+1);
    page.onRob({currentTarget:{dataset:{rob:'no'}}});
    assert.equal(sent.length,1);
    assert.equal(page.data.secondsLeft,0);
  } finally { ws.send=original; }
});

test('斗地主托管时禁止选牌出牌，允许取消，恢复手动新回合', () => {
  const page=instantiate(cardsDef);
  const state=makeState({gameType:'doudizhu',phase:'playing',game:{
    stage:'cards',currentPlayerId:'p_guest',turnId:'auto1',deadlineAt:11500,serverNow:10000,
    myHand:[4,8],autoPlayers:['p_guest'],lastAutoAction:{playerIds:['p_guest'],action:'play'}
  }});
  const sent=[];
  const original=ws.send;
  ws.send=(type,payload)=>{sent.push(payload);return Promise.resolve();};
  try {
    page.applyState(state);
    assert.equal(page.data.autoActive,true);
    assert.equal(page.data.currentAuto,true);
    assert.match(page.data.lastAutoText,/托管出牌/);
    page.onCardTap({currentTarget:{dataset:{id:4}}});
    page.onPlay();
    assert.deepEqual(page.data.selectedIds,[]);
    assert.equal(sent.length,0);
    page.onCancelAuto();
    assert.deepEqual(sent[0],{action:'auto.cancel'});
    page.applyState({...state,game:{...state.game,turnId:'manual2',deadlineAt:30000,autoPlayers:[]}});
    assert.equal(page.data.autoActive,false);
    page.onCardTap({currentTarget:{dataset:{id:4}}});
    page.onPlay();
    assert.deepEqual(sent[1],{action:'play',cards:[4],turnId:'manual2'});
  } finally { ws.send=original; }
});

test('斗地主明牌确认弹窗不允许跨回合提交', () => {
  const page=instantiate(cardsDef);
  const state=makeState({gameType:'doudizhu',phase:'playing',game:{
    stage:'bidding',currentPlayerId:'p_host',turnId:'bid1',deadlineAt:10000,serverNow:0
  }});
  const sent=[];
  const original=ws.send;
  const modal=wx.showModal;
  let confirm;
  ws.send=(type,payload)=>{sent.push(payload);return Promise.resolve();};
  wx.showModal=options=>{confirm=options.success;};
  try {
    page.applyState(state);
    page.onReveal();
    page.applyState({...state,game:{...state.game,turnId:'bid2'}});
    confirm({confirm:true});
    assert.equal(sent.length,0);
  } finally { ws.send=original; wx.showModal=modal; }
});

test('斗地主房主单人开启 AI 补位后即可开局，默认仍需三人', () => {
  const page=instantiate(roomDef);
  page.roomId='123456';
  const s=makeState({gameType:'doudizhu',you:{playerId:'p_host',isHost:true}});
  s.players=s.players.slice(0,1);
  page.applyState(s);
  assert.equal(page.data.canStart,false);
  page.onFillBots({detail:{value:true}});
  assert.equal(page.data.canStart,true);
  const original=ws.send;
  let payload;
  ws.send=(type,p)=>{payload=p;return Promise.resolve();};
  try {page.onStartTap();assert.deepEqual(payload,{truthDare:false,aiLevel:'hard',fillBots:true});}
  finally {ws.send=original;}
});

test('21 点单人 AI 庄家可开始，真人轮庄至少两人', () => {
  const page=instantiate(roomDef);page.roomId='123456';
  const s=makeState({gameType:'blackjack',you:{playerId:'p_host',isHost:true}});
  s.players=s.players.slice(0,1);
  page.applyState(s);
  assert.equal(page.data.canStart,true);
  page.onDealerMode({currentTarget:{dataset:{mode:'rotate'}}});
  assert.equal(page.data.canStart,false);
  page.onDealerMode({currentTarget:{dataset:{mode:'ai'}}});
  const original=ws.send;
  let payload;
  ws.send=(type,p)=>{payload=p;return Promise.resolve();};
  try {page.onStartTap();assert.deepEqual(payload,{dealerMode:'ai',truthDare:false});}
  finally {ws.send=original;}
});

require('../../miniprogram/pages/blackjack/blackjack.js');
const blackjackDef=capturedPage;
test('21 点庄家暗牌隐藏，合法操作带回合标识，超时不由客户端发送', () => {
  const page=instantiate(blackjackDef);
  const state=makeState({gameType:'blackjack',phase:'playing',game:{
    stage:'players',dealerId:'ai_dealer',dealerCards:[9,null],dealerPoints:null,
    turnId:'bj1',deadlineAt:20000,serverNow:0,currentPlayerId:'p_guest',availableActions:['hit','stand','split'],
    hands:{p_guest:[{cards:[7,20],points:16,status:'playing'}]},scores:{p_guest:0,ai_dealer:0}
  }});
  const original=ws.send,sent=[];
  ws.send=(type,p)=>{sent.push(p);return Promise.resolve();};
  try {
    page.applyState(state);
    assert.equal(page.data.dealerName,'AI 庄家');
    assert.equal(page.data.dealerCards[1].hidden,true);
    assert.equal(page.data.secondsLeft,20);
    page.onAction({currentTarget:{dataset:{action:'double'}}});
    assert.equal(sent.length,0);
    page.onAction({currentTarget:{dataset:{action:'split'}}});
    assert.deepEqual(sent,[{action:'split',turnId:'bj1'}]);
    page.applyState(state);
    page.refreshClock(page.localDeadline+1);
    page.onAction({currentTarget:{dataset:{action:'hit'}}});
    assert.equal(sent.length,1);
  } finally {ws.send=original;}
});

test('21 点结算显示分牌结果与累计积分，败方可选择跳过', () => {
  const page=instantiate(blackjackDef);
  const state=makeState({gameType:'blackjack',phase:'finished',game:{
    stage:'finished',dealerId:'ai_dealer',dealerCards:[9,6],dealerPoints:17,
    hands:{p_guest:[{cards:[9,5],points:16,status:'stood',result:'loss',delta:-2}]},
    scores:{p_guest:-2,ai_dealer:2},roundScores:{p_guest:-2,ai_dealer:2},
    truthDare:true,challenges:[{playerId:'p_guest',status:'pending'}]
  }});
  const original=ws.send,sent=[];
  ws.send=(type,p)=>{sent.push(p);return Promise.resolve();};
  try {
    page.applyState(state);
    assert.equal(page.data.dealerScore,2);
    assert.equal(page.data.players.find(p=>p.me).hands[0].info,'负 · -2');
    assert.equal(page.data.canChooseChallenge,true);
    page.onChallenge({currentTarget:{dataset:{kind:'skip'}}});
    assert.deepEqual(sent,[{action:'challenge.choose',kind:'skip'}]);
  } finally {ws.send=original;}
});

test('21 点多人默认随机真人庄家，房主可配置人数上限，离线不准开局', async () => {
  reset();
  const page = instantiate(roomDef);
  page.onLoad({roomId:'123456'});
  const s = makeState({gameType:'blackjack',maxPlayers:6,you:{playerId:'p_host',isHost:true}});
  s.players[1].ready = true;
  page.applyState(s);
  assert.equal(page.data.dealerMode, 'random');
  assert.equal(page.data.canStart, true);
  const originalSend=ws.send, originalRequest=ws.request;
  const calls=[];
  ws.send=(type,payload)=>{calls.push({type,payload});return Promise.resolve();};
  ws.request=async (type,payload,options)=>{calls.push({type,payload,options});};
  try {
    page.onStartTap();
    assert.deepEqual(calls[0],{type:'game.start',payload:{dealerMode:'random',truthDare:false}});
    await page.onBlackjackCapacity({detail:{value:11}});
    assert.deepEqual(calls[1],{type:'room.configure',payload:{maxPlayers:12},options:{expectRoomId:'123456'}});
    await page.onBlackjackCapacity({detail:{value:0}});
    assert.equal(calls.length,2);
    page.applyState({...s,maxPlayers:12,players:[s.players[0],{...s.players[1],online:false}]});
    assert.equal(page.data.maxPlayers,12);
    assert.equal(page.data.hasOffline,true);
    assert.equal(page.data.canStart,false);
    page.onDealerMode({currentTarget:{dataset:{mode:'ai'}}});
    assert.equal(page.data.canStart,false);
    page.applyState({...s,maxPlayers:12});
    assert.equal(page.data.dealerMode,'ai','显式选择 AI 不被成员广播覆盖');
    assert.equal(page.data.canStart,true);
  } finally {ws.send=originalSend;ws.request=originalRequest;}
});

const roomExit = require('../../miniprogram/utils/room-exit');

test('进入游戏/切后台只取消订阅，原生返回卸载房间才定向退出并等待确认', async () => {
  reset();
  const page=instantiate(roomDef);
  page.onLoad({roomId:'123456'});
  appStub.globalData.session={roomId:'123456',token:'seat-token'};
  const oldConnect=ws.connect, oldRequest=ws.request;
  const calls=[];
  let confirm;
  ws.connect=()=>Promise.resolve();
  ws.request=(type,payload,opts)=>{
    calls.push({type,payload,opts});
    return new Promise(resolve=>{confirm=resolve;});
  };
  try {
    page.onHide();
    assert.equal(appStub.globalData.session.token,'seat-token');
    assert.equal(calls.length,0);
    page.onUnload();
    assert.equal(appStub.globalData.session,null,'立即撤销自动重连凭证');
    await new Promise(resolve=>setImmediate(resolve));
    assert.deepEqual(calls,[{type:'room.leave',payload:{roomId:'123456',token:'seat-token'},opts:{expectRoomId:'123456',responseType:'room.leave.ack'}}]);
    let finished=false;
    const waiting=roomExit.waitForLeave().then(()=>{finished=true;});
    await new Promise(resolve=>setImmediate(resolve));
    assert.equal(finished,false,'不能把发送成功当作退出成功');
    confirm({roomId:'123456'});
    await waiting;
    assert.equal(finished,true);
    // 迟到的旧房间卸载不能误清理另一个房间的会话。
    appStub.globalData.session={roomId:'654321',token:'new-seat'};
    page.onUnload();
    assert.equal(appStub.globalData.session.token,'new-seat');
    assert.equal(calls.length,1);
  } finally {ws.connect=oldConnect;ws.request=oldRequest;appStub.globalData.session=null;}
});

test('对局内返回房间保持座位，离开按钮确认后退出且只等待对应 ack', async () => {
  reset();
  appStub.globalData.session={roomId:'123456',token:'game-seat'};
  const page=instantiate(blackjackDef);
  page.onLoad({roomId:'123456'});
  const oldConnect=ws.connect,oldRequest=ws.request,oldModal=wx.showModal,oldLaunch=wx.reLaunch;
  const calls=[], launches=[];
  let modal;
  ws.connect=()=>Promise.resolve();
  ws.request=async(type,payload,opts)=>{calls.push({type,payload,opts});return {roomId:'123456'};};
  wx.showModal=opts=>{modal=opts;};
  wx.reLaunch=opts=>{launches.push(opts.url);};
  try {
    page.onBackTap();
    assert.equal(appStub.globalData.session.token,'game-seat');
    assert.equal(calls.length,0);
    page.onLeaveTap();
    await modal.success({confirm:false});
    assert.equal(calls.length,0);
    page.onLeaveTap();
    await modal.success({confirm:true});
    assert.equal(calls.length,1);
    assert.equal(calls[0].type,'room.leave');
    assert.equal(appStub.globalData.session,null);
    assert.deepEqual(launches,['/pages/lobby/lobby']);
  } finally {ws.connect=oldConnect;ws.request=oldRequest;wx.showModal=oldModal;wx.reLaunch=oldLaunch;appStub.globalData.session=null;}
});

test('离开未确认时清理旧连接，禁止旧会话自动重连', async () => {
  reset();
  appStub.globalData.session={roomId:'123456',token:'lost'};
  const oldConnect=ws.connect,oldRequest=ws.request,oldClose=ws.close;
  let closed=0;
  ws.connect=()=>Promise.resolve();
  ws.request=()=>Promise.reject(new Error('网络错误'));
  ws.close=()=>{closed++;};
  try {
    assert.equal(await roomExit.leaveRoom('123456'),false);
    assert.equal(appStub.globalData.session,null);
    assert.equal(closed,1);
    assert.ok(toasts.includes('退出未确认，离线座位将自动释放'));
  } finally {ws.connect=oldConnect;ws.request=oldRequest;ws.close=oldClose;appStub.globalData.session=null;}
});

test('斗地主和21点无 game 的等待房间展示已结算正负积分及局数，新增座位为0', () => {
  for (const gameType of ['doudizhu', 'blackjack']) {
    const page = instantiate(roomDef);
    page.onLoad({roomId:'123456'});
    const s=makeState({gameType,phase:'waiting',game:null,
      cardScores:{p_host:12,p_guest:-6},completedRounds:3,
      you:{playerId:'p_host',isHost:true}});
    page.applyState(s);
    assert.equal(page.data.showCardScores,true);
    assert.equal(page.data.completedRounds,3);
    assert.deepEqual(page.data.players.map(p=>p.cardScore),[12,-6]);
    // 重新加入者拥有新的 playerId；即使昵称相同，也不能拿到离场者的分数。
    const replacement={...s.players[1],playerId:'p_new'};
    page.applyState({...s,players:[s.players[0],replacement],cardScores:{p_host:12,p_new:0}});
    assert.deepEqual(page.data.players.map(p=>[p.playerId,p.cardScore]),[['p_host',12],['p_new',0]]);
    assert.equal(page.data.completedRounds,3);
    page.applyState({...s,gameType:'bomb',cardScores:undefined,completedRounds:undefined});
    assert.equal(page.data.showCardScores,false);
    assert.equal(page.data.completedRounds,0);
  }
});

test('五子棋与中国象棋房间可邀请好友或开启单人AI，两人准备才可开始', () => {
  for (const gameType of ['gomoku','xiangqi']) {
    const page=instantiate(roomDef);page.onLoad({roomId:'123456'});
    const s=makeState({gameType,you:{playerId:'p_host',isHost:true}});
    s.players=s.players.slice(0,1);
    page.applyState(s);
    assert.equal(page.data.isBoardGame,true);
    assert.equal(page.data.canStart,false);
    page.onBoardAIToggle({detail:{value:true}});
    assert.equal(page.data.canStart,true);
    const original=ws.send, sent=[];
    ws.send=(type,p)=>{sent.push({type,p});return Promise.resolve();};
    try {
      page.onStartTap();
      assert.deepEqual(sent,[{type:'game.start',p:gameType==='xiangqi'?{fillBots:true,aiLevel:'normal'}:{fillBots:true}}]);
      const guest={playerId:'p_guest',nickname:'客人',online:true,ready:false};
      page.applyState({...s,players:[...s.players,guest]});
      assert.equal(page.data.canStart,false);
      page.applyState({...s,players:[...s.players,{...guest,ready:true}]});
      assert.equal(page.data.canStart,true);
      page.onStartTap();
      assert.deepEqual(sent[1],{type:'game.start',p:{fillBots:false}});
    } finally {ws.send=original;}
  }
});

require('../../miniprogram/pages/board/board.js');
const boardDef=capturedPage;
function cellTap(row,col){return {currentTarget:{dataset:{row,col}}};}

test('五子棋棋盘只提交当前回合的空点，不接受已占据位置', () => {
  const page=instantiate(boardDef);page.onLoad({roomId:'123456'});
  const board=Array.from({length:15},()=>Array(15).fill(null));
  board[7][7]='white';
  const game={board,sides:{black:'p_host',white:'p_guest'},currentSide:'black',currentPlayerId:'p_host',turnId:'five-1',round:1,moveCount:1,lastMove:{row:7,col:7},winningLine:[]};
  const s=makeState({gameType:'gomoku',phase:'playing',you:{playerId:'p_host',isHost:true},game});
  const calls=[];
  page.submit=(type,payload)=>calls.push({type,payload});
  page.applyState(s);
  assert.equal(page.data.rows.length,15);
  assert.equal(page.data.rows[7].cells[7].last,true);
  page.onCellTap(cellTap(7,7));page.onCellTap(cellTap(7,6));
  assert.deepEqual(calls,[{type:'game.action',payload:{action:'place',row:7,col:6,turnId:'five-1'}}]);
  page.applyState({...s,game:{...game,currentPlayerId:'p_guest',currentSide:'white',turnId:'five-2'}});
  page.onCellTap(cellTap(1,1));
  assert.equal(calls.length,1);
});

test('象棋黑方视角棋盘翻转，选中棋子显示合法着法，坐标仍使用服务端原坐标', () => {
  const page=instantiate(boardDef);page.onLoad({roomId:'123456'});
  const board=Array.from({length:10},()=>Array(9).fill(null));
  board[0][1]='bN';board[0][4]='bK';board[9][4]='rK';board[2][2]='rC';
  const game={board,sides:{red:'p_host',black:'p_guest'},currentSide:'black',currentPlayerId:'p_guest',turnId:'chess-1',round:1,moveCount:2,legalMoves:[{fromRow:0,fromCol:1,toRow:2,toCol:2}],checkSide:'black'};
  const s=makeState({gameType:'xiangqi',phase:'playing',you:{playerId:'p_guest',isHost:false},game});
  const calls=[];page.submit=(type,payload)=>calls.push({type,payload});
  page.applyState(s);
  assert.equal(page.data.rows[0].cells[0].row,9);
  assert.equal(page.data.rows[9].cells[7].label,'马');
  assert.equal(page.data.checkLabel,'黑方被将军');
  page.onCellTap(cellTap(0,1));
  assert.equal(page.data.rows[9].cells[7].selected,true);
  assert.equal(page.data.rows[7].cells[6].legal,true);
  page.onCellTap(cellTap(3,3));assert.equal(calls.length,0);
  page.onCellTap(cellTap(2,2));
  assert.deepEqual(calls,[{type:'game.action',payload:{action:'move',fromRow:0,fromCol:1,toRow:2,toCol:2,turnId:'chess-1'}}]);
  page.applyState({...s,game:{...game,currentPlayerId:'p_host',currentSide:'red',turnId:'chess-2',legalMoves:[]}});
  assert.equal(page.data.rows[9].cells[7].selected,false);
});

test('棋局结束展示胜负，房主可再来一局，非房主不能重开', () => {
  const page=instantiate(boardDef);page.onLoad({roomId:'123456'});
  const game={board:Array.from({length:15},()=>Array(15).fill(null)),sides:{black:'p_host',white:'p_guest'},round:1,moveCount:9,winnerId:'p_host',resultReason:'five',winningLine:[]};
  const s=makeState({gameType:'gomoku',phase:'finished',game,you:{playerId:'p_host',isHost:true}});
  const calls=[];page.submit=(type,payload)=>calls.push({type,payload});
  page.applyState(s);
  assert.equal(page.data.resultLabel,'你赢了');
  page.onRestart();
  assert.deepEqual(calls,[{type:'game.start',payload:{}}]);
  page.applyState({...s,you:{playerId:'p_guest',isHost:false}});
  page.onRestart();assert.equal(calls.length,1);
});

test('象棋 AI 难度可在开局前选择，真人和五子棋不携带象棋难度', () => {
  const page=instantiate(roomDef);page.onLoad({roomId:'123456'});
  const s=makeState({gameType:'xiangqi',you:{playerId:'p_host',isHost:true}});
  s.players=s.players.slice(0,1);
  page.applyState(s);
  page.onBoardAIToggle({detail:{value:true}});
  page.onXiangqiLevel({currentTarget:{dataset:{level:'hard'}}});
  assert.equal(page.data.aiLevel,'hard');
  page.applyState(s);assert.equal(page.data.aiLevel,'hard');
  const original=ws.send,calls=[];
  ws.send=(type,payload)=>{calls.push({type,payload});return Promise.resolve();};
  try {
    page.onStartTap();
    assert.deepEqual(calls[0],{type:'game.start',payload:{fillBots:true,aiLevel:'hard'}});
    page.onXiangqiLevel({currentTarget:{dataset:{level:'invalid'}}});
    assert.equal(page.data.aiLevel,'hard');
    const guest={playerId:'p_guest',nickname:'客人',online:true,ready:true};
    page.applyState({...s,players:[...s.players,guest]});
    page.onStartTap();
    assert.deepEqual(calls[1],{type:'game.start',payload:{fillBots:false}});
  } finally {ws.send=original;}
});

test('象棋 AI 思考提示、重开可换难度，广播不覆盖未提交的选项', () => {
  const page=instantiate(boardDef);page.onLoad({roomId:'123456'});
  const b=Array.from({length:10},()=>Array(9).fill(null));
  const game={board:b,sides:{red:'p_host',black:'p_guest'},botIds:['p_guest'],
    round:1,moveCount:1,aiLevel:'normal',currentPlayerId:'p_guest',currentSide:'black',turnId:'t'};
  const s=makeState({gameType:'xiangqi',phase:'playing',game,you:{playerId:'p_host',isHost:true}});
  page.applyState(s);
  assert.equal(page.data.turnLabel,'AI 正在思考…');
  const end={...s,phase:'finished',game:{...game,winnerId:'p_guest',currentPlayerId:null,turnId:null}};
  page.applyState(end);
  page.onXiangqiLevel({currentTarget:{dataset:{level:'hard'}}});
  page.applyState(end);
  assert.equal(page.data.aiLevel,'normal');
  assert.equal(page.data.nextAiLevel,'hard');
  const calls=[];page.submit=(type,payload)=>calls.push({type,payload});
  page.onRestart();
  assert.deepEqual(calls,[{type:'game.start',payload:{aiLevel:'hard'}}]);
});

test('象棋炼狱难度可在房间选择、正确显示并在结算后重开沿用或切换', () => {
  const page=instantiate(roomDef);page.onLoad({roomId:'123456'});
  const s=makeState({gameType:'xiangqi',you:{playerId:'p_host',isHost:true}});
  s.players=s.players.slice(0,1);
  page.applyState(s);
  page.onBoardAIToggle({detail:{value:true}});
  page.onXiangqiLevel({currentTarget:{dataset:{level:'inferno'}}});
  assert.equal(page.data.aiLevel,'inferno');
  page.applyState(s);assert.equal(page.data.aiLevel,'inferno');
  const original=ws.send,calls=[];
  ws.send=(type,payload)=>{calls.push({type,payload});return Promise.resolve();};
  try {
    page.onStartTap();
    assert.deepEqual(calls[0],{type:'game.start',payload:{fillBots:true,aiLevel:'inferno'}});
  } finally {ws.send=original;}
  const boardPage=instantiate(boardDef);boardPage.onLoad({roomId:'123456'});
  const game={board:Array.from({length:10},()=>Array(9).fill(null)),
    sides:{red:'p_host',black:'p_guest'},botIds:['p_guest'],round:1,moveCount:2,
    winnerId:'p_host',aiLevel:'inferno',currentPlayerId:null,turnId:null};
  const end=makeState({gameType:'xiangqi',phase:'finished',game,you:{playerId:'p_host',isHost:true}});
  boardPage.applyState(end);
  assert.equal(boardPage.data.aiLevelLabel,'炼狱');
  assert.equal(boardPage.data.nextAiLevel,'inferno');
  const sent=[];boardPage.submit=(type,payload)=>sent.push({type,payload});
  boardPage.onRestart();
  assert.deepEqual(sent[0],{type:'game.start',payload:{aiLevel:'inferno'}});
  boardPage.onXiangqiLevel({currentTarget:{dataset:{level:'hard'}}});
  boardPage.applyState(end);
  assert.equal(boardPage.data.nextAiLevel,'hard');
  boardPage.onRestart();
  assert.deepEqual(sent[1],{type:'game.start',payload:{aiLevel:'hard'}});
});

test('象棋取消简单入口，宗师仅在引擎已配置时可选择，旧难度映射为普通', () => {
  reset();
  const page=instantiate(roomDef);page.onLoad({roomId:'123456'});
  const s=makeState({gameType:'xiangqi',you:{playerId:'p_host',isHost:true}});
  s.players=s.players.slice(0,1);
  page.applyState({...s,xiangqiMasterAvailable:false});
  page.onBoardAIToggle({detail:{value:true}});
  page.onXiangqiLevel({currentTarget:{dataset:{level:'easy'}}});
  assert.equal(page.data.aiLevel,'normal');
  page.onXiangqiLevel({currentTarget:{dataset:{level:'master'}}});
  assert.equal(page.data.aiLevel,'normal');
  assert.match(toasts.at(-1),/宗师/);
  page.applyState({...s,xiangqiMasterAvailable:true});
  page.onXiangqiLevel({currentTarget:{dataset:{level:'master'}}});
  assert.equal(page.data.aiLevel,'master');
  const original=ws.send,calls=[];
  ws.send=(type,payload)=>{calls.push({type,payload});return Promise.resolve();};
  try {
    page.onStartTap();
    assert.deepEqual(calls[0],{type:'game.start',payload:{fillBots:true,aiLevel:'master'}});
    page.applyState({...s,xiangqiMasterAvailable:false});
    page.onStartTap();
    assert.equal(calls.length,1);
  } finally {ws.send=original;}
  const legacy=instantiate(roomDef);legacy.onLoad({roomId:'123456'});
  legacy.applyState({...s,phase:'finished',game:{botIds:['p_bot'],aiLevel:'easy'}});
  assert.equal(legacy.data.aiLevel,'normal');
});

test('宗师棋局可靠标记专业引擎及回退状态，未配置不能重开宗师', () => {
  reset();
  const page=instantiate(boardDef);page.onLoad({roomId:'123456'});
  const g={board:Array.from({length:10},()=>Array(9).fill(null)),sides:{red:'p_host',black:'p_guest'},
    botIds:['p_guest'],round:1,moveCount:0,aiLevel:'master',aiEngine:'pending',
    currentPlayerId:'p_host',currentSide:'red',turnId:'turn'};
  const s=makeState({gameType:'xiangqi',phase:'playing',xiangqiMasterAvailable:true,game:g,you:{playerId:'p_host',isHost:true}});
  page.applyState(s);
  assert.equal(page.data.aiLevelLabel,'宗师');
  assert.match(page.data.aiEngineLabel,/等待首次/);
  page.applyState({...s,game:{...g,aiEngine:'pikafish'}});
  assert.equal(page.data.aiEngineLabel,'Pikafish 专业引擎');
  const end={...s,phase:'finished',game:{...g,aiEngine:'fallback',winnerId:'p_host',currentPlayerId:null,turnId:null}};
  page.applyState(end);
  assert.equal(page.data.aiEngineFallback,true);
  assert.match(page.data.aiEngineLabel,/回退自研炼狱/);
  const sent=[];page.submit=(type,payload)=>sent.push({type,payload});
  page.onRestart();
  assert.deepEqual(sent[0],{type:'game.start',payload:{aiLevel:'master'}});
  page.applyState({...end,xiangqiMasterAvailable:false});
  page.onRestart();
  assert.equal(sent.length,1);
  page.onXiangqiLevel({currentTarget:{dataset:{level:'inferno'}}});
  page.onRestart();
  assert.deepEqual(sent[1],{type:'game.start',payload:{aiLevel:'inferno'}});
  page.onXiangqiLevel({currentTarget:{dataset:{level:'easy'}}});
  assert.equal(page.data.nextAiLevel,'inferno');
});
