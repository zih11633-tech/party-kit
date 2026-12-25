const gameContext = require('../../utils/game-context');
const ws = require('../../utils/ws');
const roomExit = require('../../utils/room-exit');
const { validateRange, readInteger } = require('../../utils/bomb-range');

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
    initialLow: 1,
    initialHigh: 100,
    challenge: null,
    truthDare: false,
    canChooseChallenge: false,
    restartLow: '1',
    restartHigh: '100',
    restartRangeError: '',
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
    if (state.gameType && state.gameType !== 'bomb') {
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
    const myPlayerId = state.you.playerId;
    const players = state.players || [];
    const currentPlayerId = game.currentPlayerId || '';
    const history = game.history || [];
    this.guessTurnCount = Number.isInteger(game.turnCount) ? game.turnCount : null;
    const historyView = history.map((item, index) => ({
      key: `${index}-${item.playerId}-${item.number}`,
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

    const initialLow = game.initialLow != null ? game.initialLow : 1;
    const initialHigh = game.initialHigh != null ? game.initialHigh : 100;
    const resetDraft = state.phase === 'playing' || this.data.phase !== 'finished';
    const restartPatch = resetDraft ? {
      restartLow: String(initialLow), restartHigh: String(initialHigh), restartRangeError: '',
    } : {};
    this.setData({
      initialLow,
      initialHigh,
      challenge: game.challenge || null,
      truthDare: !!game.truthDare,
      canChooseChallenge: !!(game.truthDare && game.challenge && game.challenge.status === "pending" && game.challenge.playerId === myPlayerId),
      ...restartPatch,
      guessInput: state.phase === 'playing' && this.data.phase === 'finished' ? '' : this.data.guessInput,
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
    // 保留用户原始输入（含小数、负号），合法性在提交时校验，避免静默改写数字
    const raw = String((e && e.detail && e.detail.value) || '');
    this.setData({ guessInput: raw });
  },

  onGuessTap() {
    if (!this.data.isMyTurn || this.data.sending) return;
    const raw = (this.data.guessInput || '').trim();
    const number = readInteger(raw);
    if (number === null) {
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
    ws.send('game.action', gameContext.bind(this,{ action: 'guess', number, ...(this.guessTurnCount!==null && this.guessTurnCount!==undefined?{turnCount:this.guessTurnCount}:{}) })).catch((error) => {
      this.setData({ sending: false });
      showLocalError(error, '提交失败');
    });
  },

  onChallengeChoose(e) {
    if (!this.data.canChooseChallenge || this.data.sending) return;
    const kind = e.currentTarget.dataset.kind;
    if (!['truth', 'dare', 'skip'].includes(kind)) return;
    this.setData({ sending: true });
    ws.send('game.action', gameContext.bind(this,{ action: 'challenge.choose', kind })).catch(error => {
      this.setData({ sending: false });
      showLocalError(error, '选择失败');
    });
  },

  onTruthToggle(e) {
    if (!this.data.isHost || this.data.sending) return;
    const enabled = !!e.detail.value;
    this.setData({ sending: true });
    ws.send('game.action', gameContext.bind(this,{ action: 'challenge.toggle', enabled })).catch(error => {
      this.setData({ sending: false });
      showLocalError(error, '联动设置失败');
    });
  },

  onRestartRangeInput(e) {
    if (!this.data.isHost || this.data.phase !== 'finished') return;
    const field = e.currentTarget.dataset.field;
    const patch = field === 'low' ? { restartLow: e.detail.value } :
      field === 'high' ? { restartHigh: e.detail.value } : {};
    const next = Object.assign({}, this.data, patch);
    this.setData(Object.assign({}, patch, {
      restartRangeError: validateRange(next.restartLow, next.restartHigh).error,
    }));
  },

  onRestartTap() {
    if (!this.data.isHost || this.data.phase !== 'finished' || this.data.sending) return;
    const range = validateRange(this.data.restartLow, this.data.restartHigh);
    if (range.error) {
      wx.showToast({ title: range.error, icon: 'none' });
      return;
    }
    this.setData({ sending: true });
    ws.send('game.start', gameContext.bind(this,{ low: range.low, high: range.high, truthDare: !!this.data.truthDare })).catch((error) => {
      this.setData({ sending: false });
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
