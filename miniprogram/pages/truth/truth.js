const gameContext = require('../../utils/game-context');
// 真心话大冒险：抽卡 + 房间内自定义题目。所有抽题与去重由服务端完成，页面只渲染快照。
const ws = require('../../utils/ws');
const roomExit = require('../../utils/room-exit');

const KIND_NAMES = { truth: '真心话', dare: '大冒险' };

function findName(players, playerId) {
  const player = (players || []).find((p) => p.playerId === playerId);
  return player ? player.nickname : '';
}

// 服务端业务错误已由 handleMessage 统一 toast，这里只提示连接/超时等本地错误，避免弹两次。
function showLocalError(error, fallback) {
  if (error && error.code) return;
  wx.showToast({ title: (error && error.message) || fallback, icon: 'none' });
}

Page({
  data: {
    phase: 'playing',
    pack: 'mixed',
    packName: '混合类',
    packs: [],
    current: null,
    counts: {
      truth: { kindName: '真心话', total: 0, remaining: 0 },
      dare: { kindName: '大冒险', total: 0, remaining: 0 },
    },
    historyView: [],
    historyCount: 0,
    customCount: 0,
    customKind: 'truth',
    customText: '',
    isHost: false,
    sending: false,
  },

  onLoad(options) {
    this.roomId = (options && options.roomId) || '';
    this.unsubscribe = null;
  },

  onShow() {
    this.unsubscribe = ws.onMessage((message) => this.handleMessage(message));
    const latest = ws.getLatestState();
    if (latest && latest.roomId === this.roomId) {
      this.applyState(latest);
      return;
    }
    this.rejoinRoom();
  },

  async rejoinRoom() {
    const app = getApp();
    const session = app && app.globalData && app.globalData.session;
    if (!session || session.roomId !== this.roomId || !session.token) {
      wx.showToast({ title: '房间信息已失效，请返回房间', icon: 'none' });
      return;
    }
    try {
      await ws.connect();
      await ws.request(
        'room.join',
        {
          roomId: this.roomId,
          token: session.token,
          nickname: session.nickname || '',
        },
        { expectRoomId: this.roomId }
      );
      const state = ws.getLatestState();
      if (state && state.roomId === this.roomId) this.applyState(state);
    } catch (error) {
      if (['ROOM_NOT_FOUND', 'NOT_IN_ROOM', 'INVALID_TOKEN'].includes(error.code)) {
        const current = app.globalData.session;
        if (current && current.roomId === session.roomId && current.token === session.token) {
          app.clearSession();
          wx.reLaunch({ url: '/pages/lobby/lobby' });
        }
        return;
      }
      showLocalError(error, '恢复房间失败，请返回房间');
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
      if (message.payload && message.payload.roomId === this.roomId) {
        this.applyState(message.payload);
      }
    } else if (message.type === 'error') {
      const info = message.payload || {};
      if (info.message) wx.showToast({ title: info.message, icon: 'none' });
      this.setData({ sending: false });
    } else if (message.type === 'ws.close') {
      this.setData({ sending: false });
      wx.showToast({ title: '连接已断开，正在重连…', icon: 'none' });
    }
  },

  applyState(state) {
    if (state.gameType && state.gameType !== 'truth') {
      if (!this.returningToRoom) {
        this.returningToRoom = true;
        this.setData({sending:true});
        this.onBackTap();
      }
      return;
    }
    if (state.phase === 'waiting' && state.gameId) {
      if (!this.returningToRoom) {
        this.returningToRoom = true;
        this.setData({sending:true});
        this.onBackTap();
      }
      return;
    }
    gameContext.capture(this,state);
    const game = state.game || {};
    const players = state.players || [];
    const rawCurrent = game.current || null;
    const current = rawCurrent
      ? {
          key: rawCurrent.id || `${rawCurrent.kind}-${rawCurrent.text}`,
          kind: rawCurrent.kind,
          kindName: rawCurrent.kindName || KIND_NAMES[rawCurrent.kind] || '',
          categoryName: rawCurrent.categoryName || '',
          text: rawCurrent.text,
          custom: !!rawCurrent.custom,
          byName: findName(players, rawCurrent.byPlayerId) || '玩家',
        }
      : null;

    const history = game.history || [];
    const historyView = history
      .slice(-8)
      .reverse()
      .map((item, index) => ({
        key: `${history.length - index}-${item.kind}-${item.text}`,
        kind: item.kind,
        kindName: KIND_NAMES[item.kind] || '',
        text: item.text,
        byName: findName(players, item.byPlayerId) || '玩家',
      }));

    const rawCounts = game.counts || {};
    const toCount = (kind) => {
      const item = rawCounts[kind] || {};
      return {
        kindName: item.kindName || KIND_NAMES[kind],
        total: item.total || 0,
        remaining: item.remaining || 0,
      };
    };

    const pack = game.pack || 'mixed';
    const packs = (game.packs || []).map((item) => ({
      key: item.key,
      name: item.name || item.key,
      total: item.total || 0,
    }));

    this.setData({
      phase: state.phase,
      pack,
      packName: game.packName || '混合类',
      packs,
      current,
      counts: { truth: toCount('truth'), dare: toCount('dare') },
      historyView,
      historyCount: game.historyCount || 0,
      customCount: game.customCount || 0,
      isHost: state.you.isHost,
      sending: false,
    });
  },

  onSwitchPack(e) {
    const key = e.currentTarget.dataset.key;
    if (!this.data.isHost) {
      wx.showToast({ title: '只有房主可以切换题库', icon: 'none' });
      return;
    }
    if (this.data.sending || !key || key === this.data.pack) return;
    const context = this.actionContext;
    const switchPack = () => {
      if (this.data.sending || !gameContext.same(this,context)) return;
      this.setData({ sending: true });
      ws.send('game.start', gameContext.bind(this,{ category: key })).catch((error) => {
        this.setData({ sending: false });
        showLocalError(error, '切换题库失败');
      });
    };
    if (!this.data.historyCount && !this.data.customCount) {
      switchPack();
    } else {
      wx.showModal({
        title: '切换题库',
        content: '切换后会重新洗牌，并清空本局抽题记录与自定义题，确定切换吗？',
        success: res => { if (res.confirm) switchPack(); },
      });
    }
  },

  draw(kind) {
    if (this.data.sending) return;
    this.setData({ sending: true });
    ws.send('game.action', gameContext.bind(this,{ action: 'draw', kind })).catch((error) => {
      this.setData({ sending: false });
      showLocalError(error, '抽卡失败');
    });
  },

  onDrawTruth() {
    this.draw('truth');
  },

  onDrawDare() {
    this.draw('dare');
  },

  onDrawRandom() {
    this.draw('any');
  },

  onCustomKindTap(e) {
    const kind = e.currentTarget.dataset.kind;
    if (kind === 'truth' || kind === 'dare') this.setData({ customKind: kind });
  },

  onCustomInput(e) {
    this.setData({ customText: String((e && e.detail && e.detail.value) || '') });
  },

  onAddCustom() {
    if (this.data.sending) return;
    const text = (this.data.customText || '').trim();
    if (text.length < 2 || text.length > 60) {
      wx.showToast({ title: '题目需要 2~60 个字', icon: 'none' });
      return;
    }
    this.setData({ sending: true });
    ws.send('game.action', gameContext.bind(this,{ action: 'add', kind: this.data.customKind, text })).catch(
      (error) => {
        this.setData({ sending: false });
        showLocalError(error, '添加失败');
      }
    );
    this.setData({ customText: '' });
  },

  onRestartTap() {
    ws.send('game.start', gameContext.bind(this,{})).catch((error) => {
      showLocalError(error, '操作失败');
    });
  },

  onLeaveTap() { roomExit.confirmLeave(this.roomId); },

  onBackTap() {
    wx.navigateBack({
      fail: () => {
        wx.reLaunch({ url: `/pages/room/room?roomId=${this.roomId}` });
      },
    });
  },
});
