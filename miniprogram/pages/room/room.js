const ws = require('../../utils/ws');

const GAME_NAMES = {
  bomb: '数字炸弹',
  truth: '真心话大冒险',
  werewolf: '狼人杀助手',
};

// 各玩法对应的对局页面
const GAME_PAGES = {
  bomb: '/pages/bomb/bomb',
  truth: '/pages/truth/truth',
  werewolf: '/pages/werewolf/werewolf',
};

// 处于对局中的阶段（狼人杀是 night/day/voting，数字炸弹与真心话是 playing）
const IN_GAME_PHASES = ['playing', 'night', 'day', 'voting'];

function isInGame(phase) {
  return IN_GAME_PHASES.indexOf(phase) >= 0;
}

function phaseText(phase) {
  if (phase === 'waiting') return '等待开始';
  if (phase === 'finished') return '本局结束';
  return '游戏进行中';
}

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
    phaseLabel: '等待开始',
    inGame: false,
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
    const inGame = isInGame(state.phase);
    const canStart =
      state.you.isHost &&
      state.players.length >= 2 &&
      othersReady &&
      !inGame;

    this.setData({
      roomId: state.roomId,
      gameType: state.gameType,
      gameName: GAME_NAMES[state.gameType] || '聚会玩法',
      phase: state.phase,
      phaseLabel: phaseText(state.phase),
      inGame,
      players: state.players,
      isHost: state.you.isHost,
      myPlayerId,
      myReady: me ? me.ready : false,
      canStart,
    });

    const previous = this.lastPhase;
    this.lastPhase = state.phase;
    if (inGame && !isInGame(previous) && !this.navigating) {
      this.navigating = true;
      wx.navigateTo({
        url: `${GAME_PAGES[state.gameType] || GAME_PAGES.bomb}?roomId=${state.roomId}`,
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
    wx.navigateTo({
      url: `${GAME_PAGES[this.data.gameType] || GAME_PAGES.bomb}?roomId=${this.roomId}`,
    });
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
