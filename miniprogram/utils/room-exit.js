// 主动离开与临时断线不同：先取消本地自动重连，再发送带凭证的定向退出。
const ws = require('./ws');
let pending = null;

function waitForLeave() {
  return pending || Promise.resolve(true);
}

async function connectForExit() {
  let timer;
  try {
    await Promise.race([
      ws.connect(),
      new Promise((_, reject) => { timer = setTimeout(() => reject(new Error('连接超时')), 4000); }),
    ]);
  } finally {
    clearTimeout(timer);
  }
}

function leaveRoom(roomId) {
  if (pending) return pending;
  const app = getApp();
  const session = app.globalData.session;
  if (!session || session.roomId !== roomId || !session.token) return Promise.resolve(true);
  app.clearSession();
  ws.clearLatestState();
  pending = (async () => {
    try {
      await connectForExit();
      await ws.request('room.leave', { roomId, token: session.token }, {
        expectRoomId: roomId, responseType: 'room.leave.ack',
      });
      return true;
    } catch (error) {
      // 若网络故障导致退出未确认，主动关闭旧连接，由服务端离线宽限期清理。
      if (!app.globalData.session) ws.close();
      wx.showToast({ title: '退出未确认，离线座位将自动释放', icon: 'none' });
      return false;
    } finally {
      if (!app.globalData.session) ws.clearLatestState();
    }
  })().finally(() => { pending = null; });
  return pending;
}

function confirmLeave(roomId) {
  wx.showModal({
    title: '离开房间',
    content: '确定离开？座位将被释放，牌桌可能结束当前局。',
    success: async (res) => {
      if (!res.confirm) return;
      await leaveRoom(roomId);
      if (!getApp().globalData.session) wx.reLaunch({ url: '/pages/lobby/lobby' });
    },
  });
}

module.exports = { leaveRoom, confirmLeave, waitForLeave };
