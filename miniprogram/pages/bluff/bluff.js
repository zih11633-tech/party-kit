const ws = require('../../utils/ws');
const roomExit = require('../../utils/room-exit');
const gameContext = require('../../utils/game-context');

const PATTERNS = {A:'A',J:'J',Q:'Q',K:'K',wild:'王'};
const SUITS = {spades:'♠',hearts:'♥',clubs:'♣',diamonds:'♦'};
function cardView(card, selected=false) {
  const joker=card.pattern==='wild';
  return {...card,selected,
    label:joker?(card.joker==='big'?'大王':card.joker==='small'?'小王':'王'):(PATTERNS[card.pattern]||''),
    suitText:SUITS[card.suit]||'',
    red:card.suit==='hearts'||card.suit==='diamonds'||card.joker==='big',
    joker};
}
function cardText(card) {
  const view=cardView(card);
  return view.suitText+view.label;
}
const MODE_NAMES = {reputation:'信誉',heartbeat:'心跳',points:'积分'};
function showLocalError(error, fallback) {
  if (!error || !error.code) wx.showToast({title:(error && error.message)||fallback, icon:'none'});
}
Page({
  data:{roomId:'',turnId:null,secondsLeft:null,clockExpired:false,sending:false,
    phase:'',stage:'',mode:'',modeName:'',round:1,handNumber:1,target:'',players:[],hand:[],selectedIds:[],
    isMyTurn:false,isHost:false,autoActive:false,finalChoice:false,canChallenge:false,lastText:'',resultText:'',
    revealedText:'',winnerText:'',truthDare:false,challenges:[],canChooseChallenge:false},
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
    if (state.gameType && state.gameType !== 'bluff') {
      if (!this.returningToRoom) {
        this.returningToRoom = true;
        this.setData({sending:true});
        this.onBackTap();
      }
      return;
    }
    if (state.gameType !== 'bluff') return;
    if (state.phase === 'waiting') {
      this.localDeadline=null;
      this.stopClock();
      if (!this.returningToRoom) {
        this.returningToRoom=true;
        wx.showToast({title:'牌桌已重置，已结算积分保留',icon:'none'});
        this.onBackTap();
      }
      return;
    }
    gameContext.capture(this,state);
    const g=state.game||{}, me=state.you.playerId, turnId=g.turnId||null;
    const sameTurn=turnId===this.data.turnId;
    if (state.phase==='playing' && Number.isFinite(g.deadlineAt) && Number.isFinite(g.serverNow)) {
      const end=(receivedAt==null?Date.now():receivedAt)+Math.max(0,g.deadlineAt-g.serverNow);
      this.localDeadline=sameTurn && this.localDeadline!=null?Math.min(end,this.localDeadline):end;
    } else this.localDeadline=null;
    const isMyTurn=state.phase==='playing' && g.stage==='cards' && g.currentPlayerId===me;
    const auto=[...(g.autoPlayers||[]),...(g.offlineAutoIds||[])], autoActive=auto.includes(me);
    const own=g.myHand||[];
    const selectedIds=sameTurn && isMyTurn && !autoActive && !g.finalChoice ?
      this.data.selectedIds.filter(id=>own.some(c=>c.id===id)) : [];
    const players=(state.players||[]).map(p=>({...p,current:p.playerId===g.currentPlayerId,
      score:(g.scores||{})[p.playerId]||0,delta:(g.roundScores||{})[p.playerId]||0,
      reputation:(g.reputation||{})[p.playerId]||0,count:(g.handCounts||{})[p.playerId]||0,
      eliminated:(g.outIds||[]).includes(p.playerId),auto:auto.includes(p.playerId)}));
    const name=id=>(players.find(p=>p.playerId===id)||{}).nickname||'';
    const last=g.lastPlay, r=g.lastResult;
    const challenges=(g.challenges||[]).map(c=>({...c,name:name(c.playerId)}));
    const resultText=r?(r.kind==='challenge'?
      name(r.challengerId)+' 质疑'+name(r.claimantId)+'，'+(r.truthful?'出牌属实':'揭穿成功')+' · '+name(r.winnerId)+' 获胜':
      name(r.winnerId)+' 清空手牌'):'';
    const penaltyText=r?(r.loserIds||[]).map(id=>name(id)+' -1 分'+((r.penalties||{})[id]?' / 信誉 -'+r.penalties[id]:'')).join('；'):'';
    this.setData({roomId:state.roomId,turnId,phase:state.phase,stage:g.stage,mode:g.mode,modeName:MODE_NAMES[g.mode]||'',
      round:g.round,handNumber:g.handNumber,target:PATTERNS[g.target]||'',players,
      hand:own.map(c=>cardView(c,selectedIds.includes(c.id))),selectedIds,
      isMyTurn,isHost:state.you.isHost,autoActive,finalChoice:!!g.finalChoice,canChallenge:!!last,
      turnName:name(g.currentPlayerId),lastText:last?name(last.playerId)+' 声称出 '+last.count+' 张'+(PATTERNS[g.target]||''):'尚未出牌',
      resultText,penaltyText,revealedText:r?(Array.isArray(r.revealedCards)?r.revealedCards.map(cardText).join('、'):(r.revealed||[]).map(x=>PATTERNS[x]).join('、')):'',
      winnerText:(g.winnerIds||[]).map(name).join('、'),truthDare:!!g.truthDare,challenges,
      canChooseChallenge:!!g.truthDare && challenges.some(c=>c.playerId===me&&c.status==='pending'),sending:false});
    this.refreshClock();
  },
  submit(type,payload) {
    if(this.data.sending) return;
    if(type==='game.action' && ['play','challenge','accept'].includes(payload.action)) {
      if(!this.canTimedAct() || !this.data.isMyTurn || this.data.autoActive) return;
      payload={...payload,turnId:this.data.turnId};
    }
    this.setData({sending:true});
    ws.send(type,gameContext.bind(this,payload)).catch(error=>{this.setData({sending:false});showLocalError(error,'操作失败');});
  },
  onCardTap(e) {
    if(!this.canTimedAct() || !this.data.isMyTurn || this.data.autoActive || this.data.finalChoice) return;
    const id=Number(e.currentTarget.dataset.id);
    if(!this.data.hand.some(c=>c.id===id)) return;
    const selected=this.data.selectedIds;
    if(!selected.includes(id) && selected.length>=3) return;
    const selectedIds=selected.includes(id)?selected.filter(x=>x!==id):selected.concat(id);
    this.setData({selectedIds,hand:this.data.hand.map(c=>({...c,selected:selectedIds.includes(c.id)}))});
  },
  onPlay() {
    if(!this.data.finalChoice && this.data.selectedIds.length) this.submit('game.action',{action:'play',cards:this.data.selectedIds});
  },
  onChallenge() { if(this.data.canChallenge) this.submit('game.action',{action:'challenge'}); },
  onAccept() { if(this.data.finalChoice) this.submit('game.action',{action:'accept'}); },
  onCancelAuto() {
    if(this.data.phase==='playing' && this.data.autoActive) this.submit('game.action',{action:'auto.cancel'});
  },
  onTruthToggle(e) {
    if(this.data.isHost) this.submit('game.action',{action:'challenge.toggle',enabled:!!e.detail.value});
  },
  onChallengeChoose(e) {
    const kind=e.currentTarget.dataset.kind;
    if(this.data.canChooseChallenge && ['truth','dare','skip'].includes(kind)) this.submit('game.action',{action:'challenge.choose',kind});
  },
  onRestart() { if(this.data.isHost && this.data.phase==='finished') this.submit('game.start',{}); },
  onLeaveTap() { roomExit.confirmLeave(this.roomId); },

  onBackTap() { wx.navigateBack({ fail: () => wx.reLaunch({ url: '/pages/room/room?roomId=' + this.roomId }) }); },
});
