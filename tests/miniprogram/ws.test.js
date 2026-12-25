// 小程序端 WebSocket 封装测试（Node 18+，用假的 wx 模拟微信环境）。
// 运行：node --test tests/miniprogram/ws.test.js

const test = require('node:test');
const testHooks = require('node:test');
const assert = require('node:assert/strict');

function createFakeWx() {
  const sent = [];
  const storage = {};
  const task = {
    handlers: {},
    onOpen(cb) {
      this.handlers.open = cb;
    },
    onMessage(cb) {
      this.handlers.message = cb;
    },
    onClose(cb) {
      this.handlers.close = cb;
    },
    onError(cb) {
      this.handlers.error = cb;
    },
    send(opts) {
      sent.push(JSON.parse(opts.data));
      if (opts.success) opts.success();
    },
    close() {},
  };
  const wx = {
    connectSocket() {
      return task;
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
    showToast() {},
  };
  return { wx, task, sent, storage };
}

const fake = createFakeWx();
global.wx = fake.wx;

const ws = require('../../miniprogram/utils/ws');

// 结束时关闭连接，清掉心跳与重连定时器，避免进程挂着不退出
testHooks.after(() => {
  ws.close();
});

function pushMessage(message) {
  fake.task.handlers.message({ data: JSON.stringify(message) });
}

function lastSent() {
  return fake.sent[fake.sent.length - 1];
}

test('连接成功后 request 只接受 seq 和 expectRoomId 均匹配的 state', async () => {
  const opening = ws.connect();
  fake.task.handlers.open();
  await opening;
  assert.equal(ws.isConnected(), true);

  const req = ws.request('room.join', { roomId: '111111' }, { expectRoomId: '111111' });
  assert.equal(lastSent().type, 'room.join');
  const requestSeq = lastSent().seq;

  let settled = false;
  req.then(
    () => {
      settled = true;
    },
    () => {
      settled = true;
    }
  );

  // 其他房间的 state 不应被认作本次请求的结果
  pushMessage({ type: 'state', seq: requestSeq, payload: { roomId: '222222', phase: 'waiting' } });
  await new Promise((resolve) => setTimeout(resolve, 10));
  assert.equal(settled, false);

  pushMessage({ type: 'state', seq: null, payload: { roomId: '111111', phase: 'waiting' } });
  await new Promise((resolve) => setTimeout(resolve, 10));
  assert.equal(settled, false, '同房间广播也不能完成请求');
  pushMessage({ type: 'state', seq: requestSeq, payload: { roomId: '111111', phase: 'waiting' } });
  const state = await req;
  assert.equal(state.roomId, '111111');
});

test('request 收到对应 seq 的 error 时 reject 并带 code', async () => {
  const req = ws.request('room.join', { roomId: '111111' }, { expectRoomId: '111111' });
  const message = lastSent();
  pushMessage({
    type: 'error',
    seq: message.seq,
    payload: { code: 'ROOM_FULL', message: '房间人数已满' },
  });
  await assert.rejects(
    req,
    (error) => error.code === 'ROOM_FULL' && error.message === '房间人数已满'
  );
});

test('room.create 不带 expectRoomId 时也必须匹配 seq', async () => {
  const req = ws.request('room.create', { nickname: '房主', gameType: 'bomb' });
  pushMessage({ type: 'state', seq: lastSent().seq, payload: { roomId: '888888', phase: 'waiting' } });
  const state = await req;
  assert.equal(state.roomId, '888888');
});

test('onMessage 订阅者能收到 state，且 latestState 同步更新', async () => {
  const seen = [];
  const unsubscribe = ws.onMessage((message) => seen.push(message.type));
  pushMessage({ type: 'state', seq: null, payload: { roomId: '777777', phase: 'playing' } });
  unsubscribe();
  const receivedAfter = Date.now();
  pushMessage({ type: 'state', seq: null, payload: { roomId: '777777', phase: 'finished' } });
  assert.ok(ws.getLatestStateReceivedAt() >= receivedAfter);
  assert.ok(ws.getLatestStateReceivedAt() <= Date.now());

  assert.deepEqual(seen, ['state'], '取消订阅后不再收到通知');
  assert.equal(ws.getLatestState().phase, 'finished', 'latestState 始终跟随最新 state');
});

test('断线重连成功后自动用 token 恢复座位，空昵称不发送 nickname 字段', async () => {
  fake.storage.party_session = {
    roomId: '111111',
    playerId: 'p_x',
    token: 'tok-abc',
    nickname: '',
  };

  const pending = ws.request('room.join', { roomId: '111111' });
  fake.task.handlers.close();
  await assert.rejects(pending, /连接已断开/);
  assert.equal(ws.getLatestState(), null);
  assert.equal(ws.getLatestStateReceivedAt(), null);
  assert.equal(ws.isConnected(), false);

  // 等待自动重连（首次重连延迟 1s）
  await new Promise((resolve) => setTimeout(resolve, 1200));
  fake.task.handlers.open();
  await new Promise((resolve) => setTimeout(resolve, 10));

  const rejoin = fake.sent.filter((m) => m.type === 'room.join').pop();
  assert.ok(rejoin, '重连后应发送 room.join');
  assert.equal(rejoin.payload.roomId, '111111');
  assert.equal(rejoin.payload.token, 'tok-abc');
  assert.equal('nickname' in rejoin.payload, false);
});

test('自动重连发现座位已释放，删除旧 token 而非重新创建座位', async () => {
  const rejoin=fake.sent.filter(m=>m.type==='room.join').pop();
  assert.equal(rejoin.payload.token,'tok-abc');
  pushMessage({type:'error',seq:rejoin.seq,payload:{code:'INVALID_TOKEN',message:'座位已释放'}});
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(fake.storage.party_session,undefined);
  assert.equal(ws.getLatestState(),null);
});

test('room.leave 只接受指定房间、seq 和类型的确认，普通广播不算成功', async () => {
  const req=ws.request('room.leave',{roomId:'111111',token:'tok'},{
    expectRoomId:'111111',responseType:'room.leave.ack',
  });
  const seq=lastSent().seq;
  let settled=false;
  req.then(()=>{settled=true;});
  pushMessage({type:'state',seq,payload:{roomId:'111111'}});
  pushMessage({type:'room.leave.ack',seq:seq-1,payload:{roomId:'111111'}});
  pushMessage({type:'room.leave.ack',seq,payload:{roomId:'222222'}});
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(settled,false);
  pushMessage({type:'room.leave.ack',seq,payload:{roomId:'111111'}});
  assert.deepEqual(await req,{roomId:'111111'});
});

test('旧玩法动作携带当前游戏代号，定向踢人清除对应座位且不重连', async()=>{
  pushMessage({type:'state',seq:null,payload:{roomId:'111111',gameEpoch:3}});
  await ws.send('game.action',{action:'guess',number:5});
  assert.equal(lastSent().payload.gameEpoch,3);
  fake.storage.party_session={roomId:'111111',playerId:'p_x',token:'tok'};
  const launches=[]; fake.wx.reLaunch=o=>launches.push(o.url);
  pushMessage({type:'room.removed',payload:{roomId:'111111',playerId:'different'}});
  assert.equal(fake.storage.party_session.token,'tok');
  pushMessage({type:'room.removed',payload:{roomId:'111111',playerId:'p_x'}});
  assert.equal(fake.storage.party_session,undefined);
  assert.equal(ws.isConnected(),false);
  assert.equal(ws.getLatestState(),null);
  assert.deepEqual(launches,['/pages/lobby/lobby']);
  delete fake.wx.reLaunch;
});

test('连接错误不依赖 close 回调：打开前和打开后均能恢复', async()=>{
  const oldTask=fake.task;
  const opening=ws.connect();
  oldTask.handlers.error();
  await assert.rejects(opening,/连接服务器失败/);
  assert.equal(ws.isConnected(),false);
  const oldOpen=oldTask.handlers.open, oldMessage=oldTask.handlers.message;
  // 新 SocketTask 与过期任务分离，过期回调不能污染新连接。
  const next=createFakeWx().task;
  const original=fake.wx.connectSocket;
  fake.wx.connectSocket=()=>next;
  try {
    const retry=ws.connect();
    oldOpen();
    assert.equal(ws.isConnected(),false);
    next.handlers.open();
    await retry;
    oldMessage({data:JSON.stringify({type:'state',payload:{roomId:'old'}})});
    assert.equal(ws.getLatestState(),null);
    const pending=ws.request('room.create',{nickname:'甲'});
    next.handlers.error();
    await assert.rejects(pending,/连接已断开/);
    assert.equal(ws.isConnected(),false);
    assert.equal(ws.getLatestState(),null);
  } finally {ws.close();fake.wx.connectSocket=original;}
});

test('页面捕获的旧对局标识不会被较新的 WebSocket 缓存改写',async()=>{
  const opening=ws.connect();
  fake.task.handlers.open();
  await opening;
  pushMessage({type:'state',payload:{roomId:'999999',gameId:'new',gameEpoch:5,you:{playerId:'new-seat'}}});
  const old={roomId:'111111',actorId:'old-seat',gameId:'old',gameEpoch:2,action:'guess',number:9};
  await ws.send('game.action',old);
  assert.deepEqual(lastSent().payload,old);
  const pending=ws.request('player.ready',{...old,ready:true});
  const sent=lastSent();
  assert.equal(sent.payload.gameId,'old');
  pushMessage({type:'error',seq:sent.seq,payload:{code:'STALE_ROOM'}});
  await assert.rejects(pending,e=>e.code==='STALE_ROOM');
  ws.close();
});

test('连接建立超时后废弃任务，迟到 open 不会恢复假连接',async()=>{
  const originalSet=global.setTimeout, originalClear=global.clearTimeout;
  let timeout;
  const token={};
  global.setTimeout=(cb,ms)=>ms===8000?(timeout=cb,token):originalSet(cb,ms);
  global.clearTimeout=t=>{if(t!==token)originalClear(t);};
  try {
    const opening=ws.connect();
    const open=fake.task.handlers.open;
    timeout();
    await assert.rejects(opening,/连接服务器超时/);
    open();
    assert.equal(ws.isConnected(),false);
  } finally {ws.close();global.setTimeout=originalSet;global.clearTimeout=originalClear;}
});
