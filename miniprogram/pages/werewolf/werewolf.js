const gameContext = require('../../utils/game-context');
// 狼人杀主持人助手：玩家看自己的身份牌；主持人（房主）看全场身份并控制阶段与倒计时。
const ws = require('../../utils/ws');
const roomExit = require('../../utils/room-exit');

const PHASE_NAMES = { night: '夜晚', day: '白天发言', voting: '投票', finished: '结算' };
const TIMER_PRESETS = [60, 90, 120];

function findName(players, playerId) {
  const player = (players || []).find((p) => p.playerId === playerId);
  return player ? player.nickname : '';
}

// 服务端业务错误已由 handleMessage 统一 toast，这里只提示连接/超时等本地错误，避免弹两次。
function showLocalError(error, fallback) {
  if (error && error.code) return;
  wx.showToast({ title: (error && error.message) || fallback, icon: 'none' });
}

function formatMs(ms) {
  const totalSeconds = Math.max(0, Math.ceil(ms / 1000));
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  const mm = minutes < 10 ? `0${minutes}` : `${minutes}`;
  const ss = seconds < 10 ? `0${seconds}` : `${seconds}`;
  return `${mm}:${ss}`;
}

Page({
  data: {
    phase: 'night',
    phaseName: '夜晚',
    round: 1,
    boardSize: 0,
    winner: null,
    customMode: false,
    hostParticipates: false,
    canSeeAll: false,
    finished: false,
    showFlow: true,
    voteView: [],
    winnerName: '',
    isHost: false,
    myPlayerId: '',
    yourRoleName: '',
    yourRoleHint: '',
    roleView: [],
    aliveCount: 0,
    eliminatedView: [],
    timerHasValue: false,
    timerText: '',
    timerRunning: false,
    timerTotalSeconds: 0,
    presets: TIMER_PRESETS,
    canNext: false,
    nextLabel: '',
    canVote: false,
    sending: false,
  },

  onLoad(options) {
    this.roomId = (options && options.roomId) || '';
    this.unsubscribe = null;
    this.tickHandle = null;
    this.timer = null;
    this.serverOffset = 0;
    this.returningToRoom = false;
  },

  onShow() {
    this.unsubscribe = ws.onMessage((message) => this.handleMessage(message));
    this.startTick();
    const latest = ws.getLatestState();
    if (latest && latest.roomId === this.roomId) {
      this.applyState(latest);
      return;
    }
    this.rejoinRoom();
  },

  onHide() {
    this.cleanup();
  },

  onUnload() {
    this.cleanup();
  },

  cleanup() {
    if (this.unsubscribe) {
      this.unsubscribe();
      this.unsubscribe = null;
    }
    this.stopTick();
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
    if (state.gameType && state.gameType !== 'werewolf') {
      if (!this.returningToRoom) {
        this.returningToRoom = true;
        this.setData({sending:true});
        this.onBackTap();
      }
      return;
    }
    if (state.phase === 'waiting') {
      this.timer = null;
      this.setData({ yourRoleName: '', yourRoleHint: '', roleView: [], voteView: [], sending: false });
      if (!this.returningToRoom) {
        this.returningToRoom = true;
        this.onBackTap();
      }
      return;
    }
    gameContext.capture(this,state);
    const game = state.game || {};
    const players = state.players || [];
    const isHost = !!(state.you && state.you.isHost);
    const phase = game.phase || state.phase || 'night';
    const customMode = game.mode === 'custom';
    const hostParticipates = !!game.hostParticipates;
    const canSeeAll = isHost && !hostParticipates && game.canSeeAll !== false;
    const roles = canSeeAll ? (game.roles || []) : [];
    const aliveIds = game.aliveIds || [];

    const roleView = roles.map((item) => ({
      playerId: item.playerId,
      nickname: findName(players, item.playerId) || '已离开',
      role: item.role,
      roleName: item.roleName || '',
      alive: aliveIds.indexOf(item.playerId) >= 0,
    }));

    const voteView = (isHost ? aliveIds : []).map(id => ({
      playerId: id,
      nickname: findName(players, id) || '玩家',
    }));
    const eliminatedView = (game.eliminated || []).map((id, index) => ({
      key: `${index}-${id}`,
      playerId: id,
      name: findName(players, id) || '玩家',
    }));

    this.timer = game.timer || null;
    if (this.timer && this.timer.serverNow) {
      this.serverOffset = this.timer.serverNow - Date.now();
    } else {
      this.serverOffset = 0;
    }

    this.setData({
      phase,
      customMode,
      hostParticipates,
      canSeeAll,
      finished: phase === 'finished',
      showFlow: customMode === this.data.customMode ? this.data.showFlow : !customMode,
      voteView,
      phaseName: game.phaseName || PHASE_NAMES[phase] || phase,
      round: game.round || 1,
      boardSize: game.boardSize || 0,
      winner: game.winner || null,
      winnerName: game.winnerName || '',
      isHost,
      myPlayerId: (state.you && state.you.playerId) || '',
      yourRoleName: game.yourRoleName || '',
      yourRoleHint: game.yourRoleHint || '',
      roleView,
      aliveCount: aliveIds.length,
      eliminatedView,
      timerHasValue: !!this.timer,
      timerRunning: !!(this.timer && this.timer.running),
      timerTotalSeconds: this.timer ? this.timer.totalSeconds : 0,
      canNext: isHost && (phase === 'night' || phase === 'day'),
      nextLabel: phase === 'night' ? '进入白天发言' : phase === 'day' ? '进入投票' : '',
      canVote: isHost && phase === 'voting',
      sending: false,
    });
    this.refreshTimer();
  },

  startTick() {
    this.stopTick();
    this.tickHandle = setInterval(() => this.refreshTimer(), 250);
  },

  stopTick() {
    if (this.tickHandle) {
      clearInterval(this.tickHandle);
      this.tickHandle = null;
    }
  },

  refreshTimer() {
    const timer = this.timer;
    if (!timer) {
      this.setData({ timerHasValue: false, timerRunning: false, timerText: '' });
      return;
    }
    let remaining = timer.remainingMs || 0;
    if (timer.running && timer.endsAt) {
      remaining = Math.max(0, timer.endsAt - (Date.now() + this.serverOffset));
    }
    let timerText = formatMs(remaining);
    if (remaining <= 0 && timer.running) timerText = '时间到';
    this.setData({
      timerHasValue: true,
      timerRunning: !!(timer.running && remaining > 0),
      timerText,
    });
  },

  sendAction(action, payload) {
    if (this.data.sending) return;
    this.setData({ sending: true });
    const body = Object.assign({ action }, payload || {});
    ws.send('game.action', gameContext.bind(this,body)).catch((error) => {
      this.setData({ sending: false });
      showLocalError(error, '操作失败');
    });
  },

  onTimerPreset(e) {
    const seconds = Number(e.currentTarget.dataset.seconds);
    if (!seconds) return;
    this.sendAction('timer.start', { seconds });
  },

  onTimerPause() {
    this.sendAction('timer.pause');
  },

  onTimerResume() {
    this.sendAction('timer.resume');
  },

  onTimerClear() {
    this.sendAction('timer.clear');
  },

  onNextPhase() {
    this.sendAction('phase.next');
  },

  onVoteOut(e) {
    const context=this.actionContext, phase=this.data.phase, round=this.data.round;
    const targetId = e.currentTarget.dataset.id;
    const target = this.data.voteView.find((item) => item.playerId === targetId);
    const name = target ? target.nickname : '该玩家';
    wx.showModal({
      title: '确认放逐',
      content: `确定投票放逐 ${name} 吗？`,
      success: (res) => {
        if (res.confirm && gameContext.same(this,context) && phase===this.data.phase && round===this.data.round) this.sendAction('vote.result', { targetId });
      },
    });
  },

  onVoteNoOne() {
    const context=this.actionContext, phase=this.data.phase, round=this.data.round;
    wx.showModal({
      title: '无人出局',
      content: '确定本轮无人出局，进入下一夜吗？',
      success: (res) => {
        if (res.confirm && gameContext.same(this,context) && phase===this.data.phase && round===this.data.round) this.sendAction('vote.result', { targetId: null });
      },
    });
  },

  onToggleFlow() {
    this.setData({ showFlow: !this.data.showFlow });
  },

  onFinishTap() {
    const context=this.actionContext;
    wx.showModal({
      title: '结束本局',
      content: '结束本局后可以重新发牌或调整身份配置。',
      success: res => { if (res.confirm && gameContext.same(this,context)) this.sendAction('round.finish'); },
    });
  },

  onResetTap() {
    const context=this.actionContext;
    wx.showModal({
      title: '调整身份配置',
      content: '会收回当前身份牌，所有人返回房间，重新准备后可以再次发牌。',
      success: res => { if (res.confirm && gameContext.same(this,context)) this.sendAction('round.reset'); },
    });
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
