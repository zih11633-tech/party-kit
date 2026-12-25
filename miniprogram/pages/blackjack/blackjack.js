const gameContext = require('../../utils/game-context');
const ws = require('../../utils/ws');
const roomExit = require('../../utils/room-exit');

const ACTIONS = {hit:'要牌',stand:'停牌',split:'分牌',double:'加倍',surrender:'投降'};
const RESULTS = {blackjack:'天然21点',win:'胜',loss:'负',push:'平局',bust:'爆牌',surrender:'投降'};
const STATUS = {playing:'待操作',stood:'已停牌',bust:'爆牌',surrendered:'投降'};
function cardView(id,index) {
  if (id == null) return {key:'hidden-'+index,label:'?',suit:'',hidden:true};
  const r=id%13;
  const suit=Math.floor((id%52)/13);
  return {key:'card-'+id,label:['A','2','3','4','5','6','7','8','9','10','J','Q','K'][r],
    suit:['♠','♥','♣','♦'][suit],red:suit===1 || suit===3};
}

Page({
  data:{stage:'',phase:'',round:1,dealerName:'',dealerCards:[],dealerPoints:null,dealerScore:0,dealerDelta:0,
    players:[],actions:[],myTurn:false,isHost:false,turnName:'',turnId:null,secondsLeft:null,clockExpired:false,
    truthDare:false,challenges:[],canChooseChallenge:false,lastAutoText:'',sending:false},
  onLoad(options) { this.roomId=(options && options.roomId)||''; this.localDeadline=null; },
  onShow() {
    this.stopClock();
    this.tickHandle=setInterval(()=>this.refreshClock(),200);
    this.unsubscribe=ws.onMessage(message=>this.handleMessage(message));
    const latest=ws.getLatestState();
    if (latest && latest.roomId===this.roomId) this.applyState(latest,ws.getLatestStateReceivedAt());
    else this.rejoinRoom();
  },
  async rejoinRoom() {
    const app=getApp();
    const session=app.globalData.session;
    if (!session || session.roomId!==this.roomId || !session.token) {
      wx.showToast({title:'房间信息已失效',icon:'none'});return;
    }
    try {
      await ws.connect();
      await ws.request('room.join',{roomId:this.roomId,token:session.token},{expectRoomId:this.roomId});
      const state=ws.getLatestState();
      if(state&&state.roomId===this.roomId)this.applyState(state,ws.getLatestStateReceivedAt());
    } catch(e) {
      if (['ROOM_NOT_FOUND','NOT_IN_ROOM','INVALID_TOKEN'].includes(e.code)) {
        if (app.globalData.session && app.globalData.session.token===session.token && app.globalData.session.roomId===session.roomId) {
          app.clearSession();wx.reLaunch({url:'/pages/lobby/lobby'});
        }
      } else if (!e.code) wx.showToast({title:e.message||'恢复失败',icon:'none'});
    }
  },
  stopClock(){if(this.tickHandle!=null)clearInterval(this.tickHandle);this.tickHandle=null;},
  cleanup(){this.stopClock();if(this.unsubscribe)this.unsubscribe();this.unsubscribe=null;},
  onHide(){this.cleanup();},
  onUnload(){this.cleanup();},
  handleMessage(m){
    if(m.type==='state' && m.payload.roomId===this.roomId)this.applyState(m.payload);
    else if(m.type==='error' || m.type==='ws.close'){
      this.setData({sending:false});
      wx.showToast({title:m.type==='error'?m.payload.message:'连接已断开，正在重连…',icon:'none'});
    }
  },
  refreshClock(now=Date.now()){
    const secondsLeft=this.localDeadline==null?null:Math.max(0,Math.ceil((this.localDeadline-now)/1000));
    const clockExpired=secondsLeft===0;
    if(secondsLeft!==this.data.secondsLeft || clockExpired!==this.data.clockExpired)this.setData({secondsLeft,clockExpired});
  },
  applyState(state,receivedAt=Date.now()){
    if (state.gameType && state.gameType !== 'blackjack') {
      if (!this.returningToRoom) {
        this.returningToRoom = true;
        this.setData({sending:true});
        this.onBackTap();
      }
      return;
    }
    if(state.gameType!=='blackjack')return;
    if(state.phase==='waiting'){
      this.cleanup();
      if(!this.returningToRoom){this.returningToRoom=true;wx.showToast({title:'牌桌已重置，累计积分保留',icon:'none'});this.onBackTap();}
      return;
    }
    gameContext.capture(this,state);
    const g=state.game||{},me=state.you.playerId;
    const name=id=>id==='ai_dealer'?'AI 庄家':((state.players||[]).find(p=>p.playerId===id)||{}).nickname||'';
    const dealer=(state.players||[]).find(p=>p.playerId===g.dealerId);
    const turnId=g.turnId||null;
    if(state.phase==='playing' && Number.isFinite(g.deadlineAt) && Number.isFinite(g.serverNow)){
      const end=(receivedAt==null?Date.now():receivedAt)+Math.max(0,g.deadlineAt-g.serverNow);
      this.localDeadline=turnId===this.data.turnId && this.localDeadline!=null?Math.min(this.localDeadline,end):end;
    }else this.localDeadline=null;
    const players=(state.players||[]).filter(p=>p.playerId!==g.dealerId).map(p=>{
      const id=p.playerId;
      return {...p,offlineAuto:(g.offlineAutoIds||[]).includes(id),me:id===me,score:(g.scores||{})[id]||0,delta:(g.roundScores||{})[id]||0,
        hands:((g.hands||{})[id]||[]).map((h,i)=>({...h,key:id+'-'+i,cardViews:h.cards.map(cardView),
          current:g.currentPlayerId===id&&g.currentHandIndex===i,
          info:h.result?RESULTS[h.result]+' · '+(h.delta>0?'+':'')+h.delta: h.natural?'天然21点':STATUS[h.status]||''}))};
    });
    const challenges=(g.challenges||[]).map(c=>({...c,name:name(c.playerId)}));
    const last=g.lastAutoAction;
    this.setData({stage:g.stage,phase:state.phase,round:g.round||1,dealerName:name(g.dealerId)+(g.dealerId===me?'（我）':'')+(dealer&&dealer.bot?' · AI':(dealer&&dealer.online===false?' · 离线托管':'')),dealerCards:(g.dealerCards||[]).map(cardView),
      dealerPoints:g.dealerPoints,dealerScore:(g.scores||{})[g.dealerId]||0,dealerDelta:(g.roundScores||{})[g.dealerId]||0,
      players,actions:(g.availableActions||[]).map(key=>({key,label:ACTIONS[key]})),myTurn:g.currentPlayerId===me,
      isHost:state.you.isHost,turnName:name(g.currentPlayerId),turnId,truthDare:!!g.truthDare,challenges,
      canChooseChallenge:!!g.truthDare&&challenges.some(c=>c.playerId===me&&c.status==='pending'),
      lastAutoText:last?last.playerIds.map(name).join('、')+' · 自动'+(ACTIONS[last.action]||'操作'):'',sending:false});
    this.refreshClock();
  },
  submit(type,payload){
    if(this.data.sending)return;
    this.setData({sending:true});
    ws.send(type,gameContext.bind(this,payload)).catch(e=>{this.setData({sending:false});if(!e.code)wx.showToast({title:e.message||'操作失败',icon:'none'});});
  },
  onAction(e){
    const action=e.currentTarget.dataset.action;
    if(!this.data.myTurn||this.data.clockExpired||!this.data.actions.some(a=>a.key===action)||!this.data.turnId)return;
    if(this.localDeadline!=null&&Date.now()>=this.localDeadline)return;
    this.submit('game.action',{action,turnId:this.data.turnId});
  },
  onTruthToggle(e){if(this.data.isHost)this.submit('game.action',{action:'challenge.toggle',enabled:!!e.detail.value});},
  onChallenge(e){
    const kind=e.currentTarget.dataset.kind;
    if(this.data.canChooseChallenge&&['truth','dare','skip'].includes(kind))this.submit('game.action',{action:'challenge.choose',kind});
  },
  onRestart(){if(this.data.isHost&&this.data.phase==='finished')this.submit('game.start',{});},
  onLeaveTap(){roomExit.confirmLeave(this.roomId);},
  onBackTap(){wx.navigateBack({fail:()=>wx.reLaunch({url:'/pages/room/room?roomId='+this.roomId})});}
});
