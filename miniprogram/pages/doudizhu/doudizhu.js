const ws = require('../../utils/ws');

function showLocalError(error, fallback) {
  if (!error || !error.code) wx.showToast({ title: (error && error.message) || fallback, icon: 'none' });
}

function cardView(id, selected = false) {
  const labels = ['3','4','5','6','7','8','9','10','J','Q','K','A','2'];
  const suits = ['♠','♥','♣','♦'];
  return { id, selected, label: id < 52 ? labels[Math.floor(id / 4)] : (id === 52 ? '小王' : '大王'),
    suit: id < 52 ? suits[id % 4] : '', red: id === 53 || (id < 52 && id % 2 === 1) };
}

Page({
  data: { hand: [], selectedIds: [], players: [], bottom: [], lastCards: [], stage: '', phase: '', isMyTurn: false, isHost: false, sending: false, highBid: 0, canPass: false, turnName: '', lastName: '', winnerText: '' },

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
    // 页面被刷新或直接打开时没有内存态：用本地 token 重新加入一次恢复房间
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
      if (error.code === 'ROOM_NOT_FOUND' || error.code === 'NOT_IN_ROOM') {
        app.clearSession();
        wx.reLaunch({ url: '/pages/lobby/lobby' });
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
    if (state.gameType !== 'doudizhu') return;
    if (state.phase === 'waiting') {
      wx.navigateBack({ fail: () => wx.reLaunch({ url: '/pages/room/room?roomId=' + this.roomId }) });
      return;
    }
    const g = state.game || {};
    const me = state.you.playerId;
    const players = (state.players || []).map(p => ({ ...p, count: (g.handCounts || {})[p.playerId], role: g.landlordId ? (p.playerId === g.landlordId ? '地主' : '农民') : '', current: p.playerId === g.currentPlayerId }));
    const name = id => (players.find(p => p.playerId === id) || {}).nickname || '';
    const isMyTurn = state.phase === 'playing' && g.currentPlayerId === me;
    const hand = g.myHand || [];
    const selectedIds = isMyTurn ? this.data.selectedIds.filter(id => hand.includes(id)) : [];
    this.setData({ hand: hand.map(id => cardView(id, selectedIds.includes(id))), selectedIds, players, bottom: (g.bottom || []).map(id => cardView(id)),
      lastCards: g.lastPlay ? g.lastPlay.cards.map(id => cardView(id)) : [],
      stage: g.stage, phase: state.phase, isMyTurn, isHost: state.you.isHost, sending: false, highBid: Math.max(0, ...(g.bids || []).map(b => b.bid)),
      canPass: !!g.lastPlay, turnName: name(g.currentPlayerId), lastName: g.lastPlay ? name(g.lastPlay.playerId) : '',
      winnerText: g.winnerSide === 'landlord' ? '地主获胜' : (g.winnerSide === 'farmers' ? '农民获胜' : '') });
  },

  onCardTap(e) {
    if (!this.data.isMyTurn || this.data.stage !== 'cards' || this.data.sending) return;
    const id = Number(e.currentTarget.dataset.id);
    if (!this.data.hand.some(c => c.id === id)) return;
    const selectedIds = this.data.selectedIds.includes(id) ? this.data.selectedIds.filter(x => x !== id) : this.data.selectedIds.concat(id);
    this.setData({ selectedIds, hand: this.data.hand.map(c => ({ ...c, selected: selectedIds.includes(c.id) })) });
  },

  submit(type, payload) {
    if (this.data.sending) return;
    this.setData({ sending: true });
    ws.send(type, payload).catch(error => { this.setData({ sending: false }); showLocalError(error, '操作失败'); });
  },

  onBid(e) {
    if (this.data.isMyTurn && this.data.stage === 'bidding') this.submit('game.action', { action: 'bid', bid: Number(e.currentTarget.dataset.bid) });
  },
  onPlay() {
    if (this.data.isMyTurn && this.data.selectedIds.length) this.submit('game.action', { action: 'play', cards: this.data.selectedIds });
  },
  onPass() {
    if (this.data.isMyTurn && this.data.canPass) this.submit('game.action', { action: 'pass' });
  },
  onRestart() {
    if (this.data.isHost && this.data.phase === 'finished') this.submit('game.start', {});
  },
  onBackTap() { wx.navigateBack({ fail: () => wx.reLaunch({ url: '/pages/room/room?roomId=' + this.roomId }) }); },
});
