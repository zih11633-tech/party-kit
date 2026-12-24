const ws = require('../../utils/ws');

function findName(players, playerId) {
  const player = (players || []).find((p) => p.playerId === playerId);
  return player ? player.nickname : '';
}

Page({
  data: {
    low: 1,
    high: 100,
    currentPlayerId: '',
    currentPlayerName: '',
    myPlayerId: '',
    isMyTurn: false,
    guessInput: '',
    historyView: [],
    phase: 'playing',
    bombNumber: null,
    loserName: '',
    winnerNames: '',
    lastGuessText: '',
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
    } else {
      wx.showToast({ title: '房间信息已失效，请返回房间', icon: 'none' });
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
    }
  },

  applyState(state) {
    const game = state.game || {};
    const myPlayerId = state.you.playerId;
    const players = state.players || [];
    const currentPlayerId = game.currentPlayerId || '';
    const history = game.history || [];
    const historyView = history.map((item) => ({
      playerName: findName(players, item.playerId) || '玩家',
      number: item.number,
      isMe: item.playerId === myPlayerId,
    }));

    let lastGuessText = '';
    if (game.lastGuess) {
      const name = findName(players, game.lastGuess.playerId) || '玩家';
      lastGuessText =
        game.lastGuess.result === 'boom'
          ? `${name} 猜了 ${game.lastGuess.number}，炸弹爆炸！`
          : `${name} 猜了 ${game.lastGuess.number}，安全`;
    }

    this.setData({
      low: game.low != null ? game.low : 1,
      high: game.high != null ? game.high : 100,
      currentPlayerId,
      currentPlayerName: findName(players, currentPlayerId) || '',
      myPlayerId,
      isMyTurn: state.phase === 'playing' && currentPlayerId === myPlayerId,
      historyView,
      phase: state.phase,
      bombNumber: game.bomb != null ? game.bomb : null,
      loserName: game.loserId ? findName(players, game.loserId) || '玩家' : '',
      winnerNames: (game.winnerIds || [])
        .map((id) => findName(players, id) || '玩家')
        .join('、'),
      lastGuessText,
      isHost: state.you.isHost,
      sending: false,
    });
  },

  onGuessInput(e) {
    this.setData({ guessInput: e.detail.value.replace(/\D/g, '').slice(0, 3) });
  },

  onGuessTap() {
    if (!this.data.isMyTurn || this.data.sending) return;
    const raw = (this.data.guessInput || '').trim();
    const number = Number(raw);
    if (!raw || !Number.isInteger(number)) {
      wx.showToast({ title: '请输入一个整数', icon: 'none' });
      return;
    }
    if (number < this.data.low || number > this.data.high) {
      wx.showToast({
        title: `请输入 ${this.data.low} 到 ${this.data.high} 之间的数字`,
        icon: 'none',
      });
      return;
    }
    this.setData({ sending: true, guessInput: '' });
    ws.send('game.action', { action: 'guess', number }).catch((error) => {
      this.setData({ sending: false });
      wx.showToast({ title: error.message || '提交失败', icon: 'none' });
    });
  },

  onRestartTap() {
    ws.send('game.start', {}).catch((error) => {
      wx.showToast({ title: error.message || '操作失败', icon: 'none' });
    });
  },

  onBackTap() {
    wx.navigateBack({
      fail: () => {
        wx.reLaunch({ url: `/pages/room/room?roomId=${this.roomId}` });
      },
    });
  },
});
