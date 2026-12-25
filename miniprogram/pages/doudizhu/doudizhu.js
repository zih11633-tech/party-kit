const ws = require('../../utils/ws');
const roomExit = require('../../utils/room-exit');
const gameContext = require('../../utils/game-context');

function showLocalError(error, fallback) {
  if (!error || !error.code) wx.showToast({ title: (error && error.message) || fallback, icon: 'none' });
}

const MULTIPLIER_NAMES = { rob: '抢地主', reveal: '明牌', bomb: '炸弹', rocket: '王炸', spring: '春天', anti_spring: '反春天' };
const TIMED_ACTIONS = ['bid', 'rob', 'reveal', 'double', 'play', 'pass'];
const AUTO_ACTION_NAMES = { bid: '超时自动不叫', rob: '超时自动不抢', double: '超时自动不加倍', play: '托管出牌', pass: '托管不出' };
const STAGE_NAMES = { bidding: '叫地主', robbing: '抢地主', doubling: '选择加倍', cards: '出牌', finished: '结算' };

function cardView(id, selected = false) {
  const labels = ['3','4','5','6','7','8','9','10','J','Q','K','A','2'];
  const suits = ['♠','♥','♣','♦'];
  return { id, selected, label: id < 52 ? labels[Math.floor(id / 4)] : (id === 52 ? '小王' : '大王'),
    suit: id < 52 ? suits[id % 4] : '', red: id === 53 || (id < 52 && id % 2 === 1) };
}

Page({
  data: { sortMode:'asc', hintLoading:false, aiLevelLabel:'', turnId: null, secondsLeft: null, clockExpired: false, autoActive: false, currentAuto: false, lastAutoText: '', round: 1, baseScore: 1, multiplier: 1, multiplierText: '', stageName: '', candidateName: '', revealedName: '', revealedHand: [], canDouble: false, myDouble: 0, springText: '', truthDare: false, challenges: [], canChooseChallenge: false, hand: [], selectedIds: [], players: [], bottom: [], lastCards: [], stage: '', phase: '', isMyTurn: false, isHost: false, sending: false, highBid: 0, canPass: false, turnName: '', lastName: '', winnerText: '' },

  onLoad(options) {
    this.roomId = (options && options.roomId) || '';
    this.unsubscribe = null;
    this.localDeadline = null;
    this.tickHandle = null;
  },

  onShow() {
    this.stopClock();
    this.tickHandle = setInterval(() => this.refreshClock(), 200);
    this.unsubscribe = ws.onMessage((message) => this.handleMessage(message));
    const latest = ws.getLatestState();
    if (latest && latest.roomId === this.roomId) {
      this.applyState(latest, ws.getLatestStateReceivedAt());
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
      if (state && state.roomId === this.roomId) this.applyState(state, ws.getLatestStateReceivedAt());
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
    this.stopClock();
    if (this.unsubscribe) {
      this.unsubscribe();
      this.unsubscribe = null;
    }
  },

  onUnload() {
    this.stopClock();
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

  stopClock() {
    if (this.tickHandle != null) clearInterval(this.tickHandle);
    this.tickHandle = null;
  },

  refreshClock(now = Date.now()) {
    const secondsLeft = this.localDeadline == null ? null : Math.max(0, Math.ceil((this.localDeadline - now) / 1000));
    const clockExpired = secondsLeft === 0;
    if (this.data.secondsLeft !== secondsLeft || this.data.clockExpired !== clockExpired) {
      this.setData({ secondsLeft, clockExpired });
    }
  },

  canTimedAct() {
    return this.data.phase === 'playing' && !this.data.clockExpired && !this.data.sending &&
      (this.localDeadline == null || Date.now() < this.localDeadline);
  },

  applyState(state, receivedAt = Date.now()) {
    if (state.gameType && state.gameType !== 'doudizhu') {
      if (!this.returningToRoom) {
        this.returningToRoom = true;
        this.setData({sending:true});
        this.onBackTap();
      }
      return;
    }
    if (state.gameType !== 'doudizhu') return;
    if (state.phase === 'waiting') {
      this.localDeadline = null;
      this.stopClock();
      if (!this.returningToRoom) {
        this.returningToRoom = true;
        wx.showToast({ title:'牌桌已重置，累计积分保留', icon:'none' });
        this.onBackTap();
      }
      return;
    }
    gameContext.capture(this,state);
    const g = state.game || {};
    const me = state.you.playerId;
    const turnId = g.turnId || null;
    const previousTurnId = this.data.turnId;
    // 使用消息接收时的本地时间 + 服务端剩余毫秒；前台恢复时不重置缓存倒计时。
    if (state.phase === 'playing' && Number.isFinite(g.deadlineAt) && Number.isFinite(g.serverNow)) {
      const nextDeadline = (receivedAt == null ? Date.now() : receivedAt) + Math.max(0, g.deadlineAt - g.serverNow);
      this.localDeadline = turnId === previousTurnId && this.localDeadline != null
        ? Math.min(this.localDeadline, nextDeadline) : nextDeadline;
    } else {
      this.localDeadline = null;
    }
    const autoPlayers = [...(g.autoPlayers || []), ...(g.offlineAutoIds || [])];
    const autoActive = autoPlayers.includes(me);

    const players = (state.players || []).map(p => {
      const id = p.playerId;
      const double = (g.doubles || {})[id] || 0;
      const score = (g.scores || {})[id] || 0;
      const delta = (g.roundScores || {})[id] || 0;
      return { ...p, count: (g.handCounts || {})[id], role: g.landlordId ? (id === g.landlordId ? '地主' : '农民') : '',
        current: id === g.currentPlayerId, auto: autoPlayers.includes(id), score, deltaText: delta > 0 ? '+' + delta : String(delta),
        doubleText: double ? '×' + double : (g.stage === 'doubling' ? '待选择' : '') };
    });
    const name = id => (players.find(p => p.playerId === id) || {}).nickname || '';
    const isMyTurn = state.phase === 'playing' && g.currentPlayerId === me;
    const hand = (g.myHand || []).slice().sort((a,b)=>this.data.sortMode==='desc'?b-a:a-b);
    const selectedIds = isMyTurn && g.stage === 'cards' && !autoActive && turnId === previousTurnId ? this.data.selectedIds.filter(id => hand.includes(id)) : [];
    const challenges = (g.challenges || []).map(c => ({ ...c, name: name(c.playerId) }));
    const event = g.lastAutoAction;
    const actionName = event && (event.action === 'bid' && event.bid ? 'AI 叫地主' :
      event.action === 'rob' && event.rob ? 'AI 抢地主' : AUTO_ACTION_NAMES[event.action]);
    const lastAutoText = event ? (event.playerIds || []).map(name).join('、') + ' · ' + (actionName || '自动操作') : '';
    this.setData({ turnId, aiLevelLabel:({normal:'普通',hard:'困难',inferno:'炼狱'})[g.aiLevel]||'困难', autoActive, currentAuto: autoPlayers.includes(g.currentPlayerId), lastAutoText, hand: hand.map(id => cardView(id, selectedIds.includes(id))), selectedIds, players, bottom: (g.bottom || []).map(id => cardView(id)),
      lastCards: g.lastPlay ? g.lastPlay.cards.map(id => cardView(id)) : [],
      stage: g.stage, stageName: STAGE_NAMES[g.stage] || '', phase: state.phase, isMyTurn, isHost: state.you.isHost, sending: false, highBid: Math.max(0, ...(g.bids || []).map(b => b.bid)),
      canPass: g.stage === 'cards' && !!g.lastPlay, turnName: name(g.currentPlayerId), lastName: g.lastPlay ? name(g.lastPlay.playerId) : '',
      round: g.round || 1, baseScore: g.baseScore || 1, multiplier: g.multiplier || 1,
      multiplierText: (g.multipliers || []).map(m => (MULTIPLIER_NAMES[m.reason] || m.reason) + '×' + m.factor).join(' · '),
      candidateName: name(g.candidateId), revealedName: name(g.revealedId),
      revealedHand: (g.revealedHand || []).map(id => cardView(id)),
      canDouble: state.phase === 'playing' && g.stage === 'doubling' && !(g.doubles || {})[me],
      myDouble: (g.doubles || {})[me] || 0,
      springText: g.spring === 'spring' ? '春天 ×2' : (g.spring === 'anti_spring' ? '反春天 ×2' : ''),
      truthDare: !!g.truthDare, challenges,
      canChooseChallenge: !!g.truthDare && challenges.some(c => c.playerId === me && c.status === 'pending'),
      winnerText: g.winnerSide === 'landlord' ? '地主获胜' : (g.winnerSide === 'farmers' ? '农民获胜' : '') });
    this.refreshClock();
  },

  onSortTap() {
    const sortMode=this.data.sortMode==='asc'?'desc':'asc';
    const hand=this.data.hand.slice().sort((a,b)=>sortMode==='desc'?b.id-a.id:a.id-b.id);
    this.setData({sortMode,hand});
  },
  async onHintTap() {
    if(!this.data.isMyTurn || this.data.stage!=='cards' || this.data.autoActive || !this.canTimedAct() || this.data.hintLoading)return;
    const turnId=this.data.turnId, context=this.actionContext;
    this.setData({hintLoading:true});
    try {
      const hint=await ws.request('game.hint',gameContext.bind(this,{turnId}),{expectRoomId:this.roomId,responseType:'game.hint'});
      if(!gameContext.same(this,context) || !hint || hint.turnId!==this.data.turnId || this.data.phase!=='playing' || !this.data.isMyTurn || this.data.autoActive || !this.canTimedAct())return;
      const selectedIds=hint.action==='play'?(hint.cards||[]).filter(id=>this.data.hand.some(c=>c.id===id)):[];
      this.setData({selectedIds,hand:this.data.hand.map(c=>({...c,selected:selectedIds.includes(c.id)}))});
      if(hint.action==='pass')wx.showToast({title:'建议不出，等待下一轮',icon:'none'});
    } catch(error){showLocalError(error,'获取提示失败');}
    finally{this.setData({hintLoading:false});}
  },
  onCardTap(e) {
    if (!this.data.isMyTurn || this.data.stage !== 'cards' || this.data.autoActive || !this.canTimedAct()) return;
    const id = Number(e.currentTarget.dataset.id);
    if (!this.data.hand.some(c => c.id === id)) return;
    const selectedIds = this.data.selectedIds.includes(id) ? this.data.selectedIds.filter(x => x !== id) : this.data.selectedIds.concat(id);
    this.setData({ selectedIds, hand: this.data.hand.map(c => ({ ...c, selected: selectedIds.includes(c.id) })) });
  },

  submit(type, payload) {
    if (this.data.sending) return;
    if (type === 'game.action' && TIMED_ACTIONS.includes(payload.action)) {
      if (!this.canTimedAct()) return;
      if (this.data.turnId) payload = { ...payload, turnId: this.data.turnId };
    }
    this.setData({ sending: true });
    ws.send(type, gameContext.bind(this,payload)).catch(error => { this.setData({ sending: false }); showLocalError(error, '操作失败'); });
  },

  onBid(e) {
    if (this.data.isMyTurn && this.data.stage === 'bidding') this.submit('game.action', { action: 'bid', bid: Number(e.currentTarget.dataset.bid) });
  },
  onRob(e) {
    if (this.data.isMyTurn && this.data.stage === 'robbing') this.submit('game.action', { action: 'rob', rob: e.currentTarget.dataset.rob === 'yes' });
  },
  onReveal() {
    if (this.data.stage !== 'bidding' || !this.canTimedAct()) return;
    const turnId = this.data.turnId, context=this.actionContext;
    wx.showModal({ title: '明牌当地主', content: '你将直接成为地主，并向所有玩家公开手牌，本局公共倍率 ×2。确定吗？',
      success: res => { if (res.confirm && gameContext.same(this,context) && this.data.stage === 'bidding' && this.data.turnId === turnId) this.submit('game.action', { action: 'reveal' }); } });
  },
  onDouble(e) {
    const factor = Number(e.currentTarget.dataset.factor);
    if (this.data.canDouble && [1, 2, 4].includes(factor)) this.submit('game.action', { action: 'double', factor });
  },
  onTruthToggle(e) {
    if (this.data.isHost) this.submit('game.action', { action: 'challenge.toggle', enabled: !!e.detail.value });
  },
  onChallengeChoose(e) {
    const kind = e.currentTarget.dataset.kind;
    if (this.data.canChooseChallenge && ['truth', 'dare', 'skip'].includes(kind)) this.submit('game.action', { action: 'challenge.choose', kind });
  },
  onPlay() {
    if (this.data.stage === 'cards' && this.data.isMyTurn && !this.data.autoActive && this.data.selectedIds.length) this.submit('game.action', { action: 'play', cards: this.data.selectedIds });
  },
  onPass() {
    if (this.data.stage === 'cards' && this.data.isMyTurn && !this.data.autoActive && this.data.canPass) this.submit('game.action', { action: 'pass' });
  },
  onCancelAuto() {
    if (this.data.phase === 'playing' && this.data.stage === 'cards' && this.data.autoActive) {
      this.submit('game.action', { action: 'auto.cancel' });
    }
  },
  onRestart() {
    if (this.data.isHost && this.data.phase === 'finished') this.submit('game.start', {});
  },
  onLeaveTap() { roomExit.confirmLeave(this.roomId); },

  onBackTap() { wx.navigateBack({ fail: () => wx.reLaunch({ url: '/pages/room/room?roomId=' + this.roomId }) }); },
});
