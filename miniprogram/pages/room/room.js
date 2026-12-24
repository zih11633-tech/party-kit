const ws = require('../../utils/ws');

const GAME_NAMES = {
  bomb: '数字炸弹',
};

// 服务端业务错误（带 code）已由 handleMessage 统一 toast，这里只提示连接/超时等本地错误，避免弹两次。
function showLocalError(error, fallback) {
  if (error && error.code) return;
  wx.showToast({ title: (error && error.message) || fallback, icon: 'none' });
}

Page({
  data: {
    roomId: '',
    gameType: 'bomb',
    gameName: '数字炸弹',
    phase: 'waiting',
    players: [],
    isHost: false,
    myPlayerId: '',
    myReady: false,
    canStart: false,
  },

  onLoad(options) {
    this.roomId = (options && options.roomId) || '';
    this.unsubscribe = null;
    this.lastPhase = '';
    this.navigating = false;
  },

  async onShow() {
    this.unsubscribe = ws.onMessage((message) => this.handleMessage(message));
    const app = getApp();
    const session = app.globalData.session;

    if (!this.roomId) {
      wx.reLaunch({ url: '/pages/lobby/lobby' });
      return;
    }

    // 从分享卡片进入但还没有加入：带房间号回大厅填写昵称
    if (!session || session.roomId !== this.roomId || !session.token) {
      const url = `/pages/lobby/lobby?roomId=${this.roomId}`;
      wx.redirectTo({
        url,
        fail: () => wx.reLaunch({ url }),
      });
      return;
    }

    try {
      await ws.connect();
      const latest = ws.getLatestState();
      if (!latest || latest.roomId !== this.roomId) {
        await ws.request(
          'room.join',
          {
            roomId: this.roomId,
            token: session.token,
            nickname: session.nickname || '',
          },
          { expectRoomId: this.roomId }
        );
      }
      const state = ws.getLatestState();
      if (state && state.roomId === this.roomId) {
        this.applyState(state);
      }
    } catch (error) {
      if (error.code === 'ROOM_NOT_FOUND' || error.code === 'NOT_IN_ROOM') {
        app.clearSession();
        wx.reLaunch({ url: '/pages/lobby/lobby' });
        return;
      }
      showLocalError(error, '连接房间失败');
    }
  },

  onHide() {
    if (this.unsubscribe) {
      this.unsubscribe();
      this.unsubscribe = null;
    }
  },

  onUnload() {
    if (this.unsubscribe) {
      this.unsubscribe();
      this.unsubscribe = null;
    }
  },

  handleMessage(message) {
    if (message.type === 'state') {
      this.applyState(message.payload);
    } else if (message.type === 'error') {
      const info = message.payload || {};
      if (info.message) wx.showToast({ title: info.message, icon: 'none' });
    } else if (message.type === 'ws.close') {
      wx.showToast({ title: '连接已断开，正在重连…', icon: 'none' });
    }
  },

  applyState(state) {
    if (!state || state.roomId !== this.roomId) return;
    const myPlayerId = state.you.playerId;
    const me = state.players.find((p) => p.playerId === myPlayerId);
    const othersReady = state.players
      .filter((p) => p.playerId !== state.hostId)
      .every((p) => p.ready);
    const canStart =
      state.you.isHost &&
      state.players.length >= 2 &&
      othersReady &&
      state.phase !== 'playing';

    this.setData({
      gameType: state.gameType,
      gameName: GAME_NAMES[state.gameType] || '聚会玩法',
      phase: state.phase,
      players: state.players,
      isHost: state.you.isHost,
      myPlayerId,
      myReady: me ? me.ready : false,
      canStart,
    });

    const previous = this.lastPhase;
    this.lastPhase = state.phase;
    if (state.phase === 'playing' && previous !== 'playing' && !this.navigating) {
      this.navigating = true;
      wx.navigateTo({
        url: `/pages/bomb/bomb?roomId=${state.roomId}`,
        complete: () => {
          setTimeout(() => {
            this.navigating = false;
          }, 600);
        },
      });
    }
  },

  onToggleReady() {
    if (this.data.isHost) return;
    ws.send('player.ready', { ready: !this.data.myReady }).catch((error) => {
      wx.showToast({ title: error.message || '操作失败', icon: 'none' });
    });
  },

  onStartTap() {
    ws.send('game.start', {}).catch((error) => {
      wx.showToast({ title: error.message || '开始失败', icon: 'none' });
    });
  },

  onBackToGame() {
    wx.navigateTo({ url: `/pages/bomb/bomb?roomId=${this.roomId}` });
  },

  onCopyRoomId() {
    wx.setClipboardData({ data: this.data.roomId });
  },

  onLeaveTap() {
    wx.showModal({
      title: '离开房间',
      content: '确定要离开当前房间吗？',
      success: (res) => {
        if (!res.confirm) return;
        ws.send('room.leave', {}).catch(() => {});
        getApp().clearSession();
        ws.clearLatestState();
        wx.reLaunch({ url: '/pages/lobby/lobby' });
      },
    });
  },

  onShareAppMessage() {
    return {
      title: `来一起玩${this.data.gameName}！房间号 ${this.data.roomId}`,
      path: `/pages/room/room?roomId=${this.data.roomId}`,
    };
  },
});
