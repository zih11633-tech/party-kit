// WebSocket 封装：连接、心跳、自动重连、消息分发与请求-响应。
// 页面通过 onMessage 订阅 state / error / ws.close 等消息。

const { WS_URL } = require('./config');

const listeners = new Set();

let socketTask = null;
let connected = false;
let connecting = false;
let manualClose = false;
let hasConnectedBefore = false;
let seq = 0;
let heartbeatTimer = null;
let reconnectTimer = null;
let reconnectAttempts = 0;
let latestState = null;
let latestStateReceivedAt = null;
let openPromise = null;
let cancelOpening = null;
let openTimer = null;
let lastInboundAt = 0;
const OPEN_TIMEOUT_MS = 8000;
const HEARTBEAT_INTERVAL_MS = 20000;
const HEARTBEAT_SILENCE_MS = 50000;

function nextSeq() {
  seq += 1;
  return seq;
}

function notify(message) {
  listeners.forEach((listener) => {
    try {
      listener(message);
    } catch (error) {
      console.error('ws listener error', error);
    }
  });
}

function handleMessage(message) {
  if (!message || typeof message !== 'object') return;
  if (message.type === 'room.removed') {
    const app = typeof getApp === 'function' ? getApp() : null;
    const session = app && app.globalData && app.globalData.session || wx.getStorageSync('party_session');
    const p = message.payload || {};
    if (session && session.roomId === p.roomId && session.playerId === p.playerId) {
      if (app && typeof app.clearSession === 'function') app.clearSession();
      else wx.removeStorageSync('party_session');
      clearLatestState();
      // 不触发退出请求或旧 token 重连。
      close();
      wx.reLaunch({url:'/pages/lobby/lobby'});
      wx.showToast({title:'你已被房主移出房间',icon:'none'});
    }
    return;
  }
  if (message.type === 'state') {
    latestState = message.payload;
    latestStateReceivedAt = Date.now();
  }
  notify(message);
}

function clearOpenTimer() {
  if (openTimer) clearTimeout(openTimer);
  openTimer = null;
}

function safeClose(task) {
  try { if (task) task.close({ code: 1000 }); } catch (_) {}
}

function startHeartbeat() {
  stopHeartbeat();
  heartbeatTimer = setInterval(() => {
    const task = socketTask;
    if (!task || !connected) return;
    if (Date.now() - lastInboundAt >= HEARTBEAT_SILENCE_MS) {
      loseConnection(task, '连接长时间无响应', true);
      return;
    }
    send('heartbeat', {}).catch(() => loseConnection(task, '心跳发送失败', true));
  }, HEARTBEAT_INTERVAL_MS);
}

function stopHeartbeat() {
  if (heartbeatTimer) clearInterval(heartbeatTimer);
  heartbeatTimer = null;
}

function scheduleReconnect() {
  if (manualClose || reconnectTimer) return;
  const delay = Math.min(1000 * Math.pow(2, reconnectAttempts), 8000);
  reconnectAttempts += 1;
  reconnectTimer = setTimeout(() => {
    reconnectTimer = null;
    connect().catch(() => {});
  }, delay);
}

function loseConnection(task, reason, closeTask) {
  if (socketTask !== task) return;
  const wasConnected = connected;
  socketTask = null;
  connected = false;
  connecting = false;
  latestState = null;
  latestStateReceivedAt = null;
  lastInboundAt = 0;
  clearOpenTimer();
  stopHeartbeat();
  const cancel = cancelOpening;
  cancelOpening = null;
  openPromise = null;
  if (cancel) cancel(reason);
  if (closeTask) safeClose(task);
  if (wasConnected) notify({ type: 'ws.close', seq: null, payload: {}, ts: Date.now() });
  if (!manualClose) scheduleReconnect();
}

// 断线重连成功后，用本地保存的 token 恢复房间座位。
function rejoinSavedRoom() {
  const session = wx.getStorageSync('party_session');
  if (!session || !session.roomId || !session.token) return;
  const payload = { roomId: session.roomId, token: session.token };
  if (session.nickname) payload.nickname = session.nickname;
  request('room.join', payload, { expectRoomId: session.roomId }).catch((error) => {
    if (!['ROOM_NOT_FOUND', 'INVALID_TOKEN', 'NOT_IN_ROOM'].includes(error.code)) return;
    const current = wx.getStorageSync('party_session');
    if (!current || current.roomId !== session.roomId || current.token !== session.token) return;
    const app = typeof getApp === 'function' ? getApp() : null;
    if (app && typeof app.clearSession === 'function') app.clearSession();
    else wx.removeStorageSync('party_session');
    clearLatestState();
    if (typeof wx.reLaunch === 'function') wx.reLaunch({ url: '/pages/lobby/lobby' });
  });
}

function connect(url) {
  if (connected) return Promise.resolve();
  if (connecting && openPromise) return openPromise;
  if (reconnectTimer) {
    clearTimeout(reconnectTimer);
    reconnectTimer = null;
  }
  const target = url || WS_URL;
  manualClose = false;
  connecting = true;
  openPromise = new Promise((resolve, reject) => {
    let task;
    try {
      task = wx.connectSocket({ url: target });
      if (!task) throw new Error('连接服务器失败');
    } catch (error) {
      connecting = false;
      reject(error);
      scheduleReconnect();
      return;
    }
    socketTask = task;
    let settled = false;
    cancelOpening = (reason) => {
      if (!settled) {
        settled = true;
        reject(new Error(reason || '连接已取消'));
      }
    };
    openTimer = setTimeout(() => loseConnection(task, '连接服务器超时', true), OPEN_TIMEOUT_MS);

    task.onOpen(() => {
      if (socketTask !== task || settled) return;
      const isReconnect = hasConnectedBefore;
      hasConnectedBefore = true;
      connected = true;
      connecting = false;
      reconnectAttempts = 0;
      settled = true;
      cancelOpening = null;
      clearOpenTimer();
      lastInboundAt = Date.now();
      startHeartbeat();
      // 原会话恢复优先发出，页面显式 join 与自动恢复仍由服务端幂等处理。
      if (isReconnect) rejoinSavedRoom();
      resolve();
    });

    task.onMessage((res) => {
      if (socketTask !== task) return;
      let message;
      try { message = JSON.parse(res.data); } catch (error) { return; }
      if (!message || typeof message !== 'object') return;
      lastInboundAt = Date.now();
      handleMessage(message);
    });

    task.onClose(() => loseConnection(task, '连接服务器失败', false));
    // 错误回调未必伴随 onClose；主动废弃任务并重连，不留下假连接。
    task.onError(() => loseConnection(task, '连接服务器失败', true));
  });
  return openPromise;
}

function gamePayload(type, payload) {
  const scoped = type === 'game.action' || type === 'game.start' || type === 'game.hint' ||
    type === 'room.switch' || type === 'room.configure' || type === 'room.kick' ||
    type === 'room.transfer' || type === 'player.ready';
  if (scoped && latestState && Number.isInteger(latestState.gameEpoch)) {
    const fallback = { gameEpoch:latestState.gameEpoch };
    if (typeof latestState.gameId === 'string') {
      Object.assign(fallback,{roomId:latestState.roomId, gameId:latestState.gameId});
      if(latestState.you)fallback.actorId=latestState.you.playerId;
    }
    // 页面创建操作时捕获的上下文优先，绝不能把旧操作改写成新玩法。
    return {...fallback,...payload};
  }
  return payload || {};
}
function send(type, payload) {
  if (!connected || !socketTask) {
    return Promise.reject(new Error('尚未连接服务器'));
  }
  const message = { type, seq: nextSeq(), payload: gamePayload(type, payload), ts: Date.now() };
  return new Promise((resolve, reject) => {
    socketTask.send({
      data: JSON.stringify(message),
      success: resolve,
      fail: reject,
    });
  });
}

// 发送一条消息并等待对应 seq 的 state、指定 ack 或 error。
// options: 数字（超时毫秒，兼容旧调用）或 { timeout, expectRoomId }
//   expectRoomId：只接受该房间的 state，避免把别处广播误认成本次请求结果（建房无需传）
function request(type, payload, options) {
  const opts = typeof options === 'number' ? { timeout: options } : options || {};
  const timeout = opts.timeout || 6000;
  const expectRoomId = opts.expectRoomId || null;
  const responseType = opts.responseType || 'state';
  const mySeq = nextSeq();
  return new Promise((resolve, reject) => {
    let done = false;
    let timer = null;
    const cleanup = () => {
      listeners.delete(onMessage);
      if (timer) clearTimeout(timer);
    };
    const onMessage = (message) => {
      if (done) return;
      if (message.type === responseType && message.seq === mySeq) {
        const state = message.payload;
        if (expectRoomId && (!state || state.roomId !== expectRoomId)) return;
        done = true;
        cleanup();
        resolve(state);
      } else if (message.type === 'ws.close') {
        done = true;
        cleanup();
        reject(new Error('连接已断开，请重试'));
      } else if (message.type === 'error' && message.seq === mySeq) {
        done = true;
        cleanup();
        const info = message.payload || {};
        const error = new Error(info.message || '请求失败');
        error.code = info.code || 'ERROR';
        reject(error);
      }
    };
    listeners.add(onMessage);
    timer = setTimeout(() => {
      if (done) return;
      done = true;
      cleanup();
      reject(new Error('请求超时，请检查后端是否已启动'));
    }, timeout);

    if (!connected || !socketTask) {
      done = true;
      cleanup();
      reject(new Error('尚未连接服务器'));
      return;
    }
    const fail = (error) => {
      if (done) return;
      done = true;
      cleanup();
      reject(new Error((error && (error.errMsg || error.message)) || '发送失败'));
    };
    try {
      socketTask.send({
        data: JSON.stringify({ type, seq: mySeq, payload: gamePayload(type, payload), ts: Date.now() }),
        fail,
      });
    } catch (error) { fail(error); }
  });
}

function onMessage(listener) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

function getLatestState() {
  return latestState;
}

function getLatestStateReceivedAt() {
  return latestStateReceivedAt;
}

function clearLatestState() {
  latestState = null;
  latestStateReceivedAt = null;
}

function isConnected() {
  return connected;
}

function close() {
  manualClose = true;
  if (reconnectTimer) {
    clearTimeout(reconnectTimer);
    reconnectTimer = null;
  }
  stopHeartbeat();
  clearOpenTimer();
  lastInboundAt = 0;
  const task = socketTask;
  socketTask = null;
  if (cancelOpening) cancelOpening();
  cancelOpening = null;
  safeClose(task);
  connected = false;
  connecting = false;
  hasConnectedBefore = false;
  openPromise = null;
  latestState = null;
  latestStateReceivedAt = null;
  notify({ type: 'ws.close', seq: null, payload: {}, ts: Date.now() });
}

module.exports = {
  connect,
  send,
  request,
  onMessage,
  getLatestState,
  getLatestStateReceivedAt,
  clearLatestState,
  isConnected,
  close,
};
