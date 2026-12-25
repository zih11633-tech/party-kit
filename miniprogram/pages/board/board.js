const ws = require('../../utils/ws');
const roomExit = require('../../utils/room-exit');
const gameContext = require('../../utils/game-context');

const NAMES = {gomoku:'五子棋',xiangqi:'中国象棋'};
const AI_NAMES = {normal:'普通',hard:'困难',inferno:'炼狱',master:'宗师'};
const normalizeLevel = level => level === 'easy' ? 'normal' : (Object.prototype.hasOwnProperty.call(AI_NAMES,level)?level:'');
const SIDE_NAMES = {red:'红方',black:'黑方',white:'白方'};
const PIECES = {
  rK:'帅',rA:'仕',rB:'相',rN:'马',rR:'车',rC:'炮',rP:'兵',
  bK:'将',bA:'士',bB:'象',bN:'马',bR:'车',bC:'炮',bP:'卒',
};
const REASONS = {
  five:'五连获胜',board_full:'棋盘已满，和棋',resign:'认输',
  checkmate:'将死',stalemate:'困毙',repetition:'三次重复局面，和棋',no_progress:'长时间无进展，和棋',agreement:'双方同意和棋',
};
const position = (r,c) => r + ':' + c;

Page({
  data: {
    gameType:'',title:'棋类对局',rows:[],phase:'waiting',round:1,mySide:'',myTurn:false,
    turnLabel:'',resultLabel:'',resultReason:'',turnId:null,players:[],isHost:false,sending:false,
    checkLabel:'',moveCount:0,aiLevel:'',aiLevelLabel:'',nextAiLevel:'',masterAvailable:false,aiEngineLabel:'',aiEngineFallback:false,
  },
  onLoad(options) {
    this.roomId = (options && options.roomId) || '';
    this.selection = null;
    this.game = null;
    this.gridType = null;
  },
  async onShow() {
    this.unsubscribe = ws.onMessage(m=>this.handleMessage(m));
    const cached=ws.getLatestState();
    if (cached && cached.roomId===this.roomId) {this.applyState(cached);return;}
    const app=getApp(), session=app.globalData.session;
    if (!session || session.roomId!==this.roomId || !session.token) {
      wx.reLaunch({url:'/pages/lobby/lobby'});return;
    }
    try {
      await ws.connect();
      await ws.request('room.join',{roomId:this.roomId,token:session.token},{expectRoomId:this.roomId});
      const latest=ws.getLatestState();
      if(latest && latest.roomId===this.roomId)this.applyState(latest);
    } catch(e) {
      if (['ROOM_NOT_FOUND','INVALID_TOKEN','NOT_IN_ROOM'].includes(e.code)) {
        if(app.globalData.session && app.globalData.session.token===session.token){
          app.clearSession();
          wx.reLaunch({url:'/pages/lobby/lobby'});
        }
      } else if (!e.code) wx.showToast({title:e.message||'恢复房间失败',icon:'none'});
    }
  },
  cleanup() {if(this.unsubscribe){this.unsubscribe();this.unsubscribe=null;}},
  onHide(){this.cleanup();},
  onUnload(){this.cleanup();},
  handleMessage(m) {
    if(m.type==='state' && m.payload.roomId===this.roomId)this.applyState(m.payload);
    else if(m.type==='error')wx.showToast({title:(m.payload||{}).message||'操作失败',icon:'none'});
    else if(m.type==='ws.close')this.setData({myTurn:false,sending:false,turnLabel:'连接断开，正在重连…'});
  },
  applyState(state) {
    if(!state || state.roomId!==this.roomId)return;
    if(!NAMES[state.gameType] || (this.gridType && this.gridType!==state.gameType)) {
      if(!this.returned){this.returned=true;this.cleanup();this.onBackTap();}
      return;
    }
    if(state.phase==='waiting') {
      if(!this.returned){
        this.returned=true;
        this.cleanup();
        wx.showToast({title:'棋桌已重置，返回房间',icon:'none'});
        this.onBackTap();
      }
      return;
    }
    gameContext.capture(this,state);
    const g=state.game;
    if(!g)return;
    const me=state.you.playerId;
    const mySide=Object.keys(g.sides).find(side=>g.sides[side]===me);
    const name=id=>((state.players||[]).find(p=>p.playerId===id)||{}).nickname||'';
    if(this.data.turnId!==g.turnId || !g.currentPlayerId || g.currentPlayerId!==me)this.selection=null;
    if (this.gridType!==state.gameType && typeof wx.setNavigationBarTitle==='function')wx.setNavigationBarTitle({title:NAMES[state.gameType]});
    this.gridType=state.gameType;this.game=g;this.mySide=mySide;
    const priorRound=this.data.round, priorPhase=this.data.phase;
    const playing=state.phase==='playing';
    const level=state.gameType==='xiangqi'?normalizeLevel(g.aiLevel):'';
    const engine=level==='master'?g.aiEngine:null;
    const players=Object.keys(g.sides).map(side=>{
      const id=g.sides[side],p=(state.players||[]).find(v=>v.playerId===id)||{};
      return {side, label:SIDE_NAMES[side], nickname:name(id), me:id===me, bot:!!p.bot, offlineAuto:(g.offlineAutoIds||[]).includes(id), online:p.online!==false};
    });
    this.setData({
      gameType:state.gameType,title:NAMES[state.gameType],phase:state.phase,round:g.round,mySide:SIDE_NAMES[mySide]||'',
      myTurn:playing&&g.currentPlayerId===me,turnId:g.turnId,players,isHost:state.you.isHost,
      turnLabel:playing?(g.currentPlayerId===me?'轮到你走棋':((g.offlineAutoIds||[]).includes(g.currentPlayerId)?'离线 AI 正在代为走棋…':(state.gameType==='xiangqi'&&(g.botIds||[]).includes(g.currentPlayerId))?'AI 正在思考…':('等待 '+name(g.currentPlayerId)+'（'+SIDE_NAMES[g.currentSide]+'）'))):'',
      resultLabel:playing?'':g.winnerId?(g.winnerId===me?'你赢了':name(g.winnerId)+' 获胜'):'和棋',
      resultReason:REASONS[g.resultReason]||'',checkLabel:playing&&g.checkSide?SIDE_NAMES[g.checkSide]+'被将军':'',
      moveCount:g.moveCount,
      humanAgreement:playing && !(g.botIds||[]).length && (state.players||[]).every(p=>p.online!==false),
      canUndo:!!g.canUndo, agreement:g.agreement||null,
      agreementMine:!!g.agreement && g.agreement.from===me,
      agreementText:g.agreement ? (g.agreement.kind==='undo'?'悔棋（撤回上一步）':'求和') : '',

      aiLevel:level,
      aiLevelLabel:AI_NAMES[level]||'',
      masterAvailable:state.gameType==='xiangqi'&&state.xiangqiMasterAvailable===true,
      aiEngineLabel:engine==='fallback'?'专业引擎不可用，本局回退自研炼狱':engine==='pikafish'?'Pikafish 专业引擎':level==='master'?'Pikafish · 等待首次走棋':'',
      aiEngineFallback:engine==='fallback',
      nextAiLevel:level?(playing||priorRound!==g.round||priorPhase!==state.phase||!this.data.nextAiLevel?level:this.data.nextAiLevel):'',
    });
    this.drawGrid();
  },
  drawGrid() {
    const g=this.game;
    if(!g)return;
    const xiangqi=this.gridType==='xiangqi';
    const reverse=xiangqi&&this.mySide==='black';
    const n=g.board.length,m=g.board[0].length;
    const selection=this.selection;
    const legal=new Set((g.legalMoves||[]).filter(move=>selection&&move.fromRow===selection.row&&move.fromCol===selection.col)
      .map(move=>position(move.toRow,move.toCol)));
    const winning=new Set((g.winningLine||[]).map(pair=>position(pair[0],pair[1])));
    const last=g.lastMove||{};
    const rows=Array.from({length:n},(_,i)=>{
      const cells=Array.from({length:m},(_,j)=>{
        const row=reverse?n-1-i:i,col=reverse?m-1-j:j,piece=g.board[row][col],key=position(row,col);
        const local=i>=7?i-7:i, pc=j-3, inPalace=xiangqi&&(i<=2||i>=7)&&j>=3&&j<=5;
        return {key,row,col,piece,pieceSide:xiangqi?(piece&&piece[0]==='r'?'red':'black'):piece,
          label:xiangqi?(PIECES[piece]||''):'', selected:!!(selection&&selection.row===row&&selection.col===col),
          legal:legal.has(key),win:winning.has(key),
          last:xiangqi?last.toRow===row&&last.toCol===col:last.row===row&&last.col===col,
          left:j>0,right:j<m-1,
          top:i>0&&(!xiangqi||i!==5||j===0||j===m-1),
          bottom:i<n-1&&(!xiangqi||i!==4||j===0||j===m-1),
          dr:inPalace&&local===pc&&local<2,ul:inPalace&&local===pc&&local>0,
          dl:inPalace&&local+pc===2&&local<2,ur:inPalace&&local+pc===2&&local>0,
        };
      });
      return {key:i,cells};
    });
    this.setData({rows});
  },
  async submit(type,payload) {
    if(this.data.sending)return;
    this.setData({sending:true});
    try {await ws.request(type,gameContext.bind(this,payload),{expectRoomId:this.roomId});}
    catch(e){if(!e.code)wx.showToast({title:e.message||'发送失败',icon:'none'});}
    finally{this.setData({sending:false});}
  },
  onCellTap(e) {
    if(!this.game || !this.data.myTurn || this.data.phase!=='playing' || this.data.sending)return;
    const row=Number(e.currentTarget.dataset.row),col=Number(e.currentTarget.dataset.col);
    if(!Number.isInteger(row)||!Number.isInteger(col)||!this.game.board[row]||col<0||col>=this.game.board[row].length)return;
    const piece=this.game.board[row][col], turnId=this.data.turnId;
    if(this.gridType==='gomoku') {
      if(piece)return;
      this.submit('game.action',{action:'place',row,col,turnId});
      return;
    }
    const prefix=this.mySide==='red'?'r':'b';
    if(piece&&piece[0]===prefix) {
      this.selection={row,col};
      this.drawGrid();
      return;
    }
    if(this.selection) {
      const s=this.selection;
      const valid=(this.game.legalMoves||[]).some(m=>m.fromRow===s.row&&m.fromCol===s.col&&m.toRow===row&&m.toCol===col);
      if(!valid){wx.showToast({title:'此处不能走棋',icon:'none'});return;}
      this.submit('game.action',{action:'move',fromRow:s.row,fromCol:s.col,toRow:row,toCol:col,turnId});
    }
  },
  onAgreement(e) {
    if(!this.data.humanAgreement || this.data.agreement || this.data.sending)return;
    const kind=e.currentTarget.dataset.kind;
    if(kind==='undo'&&!this.data.canUndo)return;
    if(!['undo','draw'].includes(kind))return;
    this.submit('game.action',{action:'chess.'+kind,turnId:this.data.turnId});
  },
  onAgreementReply(e) {
    if(!this.data.humanAgreement || !this.data.agreement || this.data.agreementMine || this.data.sending)return;
    this.submit('game.action',{action:'chess.reply',turnId:this.data.turnId,
      offerId:this.data.agreement.id,accept:e.currentTarget.dataset.accept==='yes'});
  },
  onResign() {
    if(this.data.phase!=='playing'||this.data.sending)return;
    const turnId=this.data.turnId, context=this.actionContext;
    wx.showModal({title:'认输',content:'确定结束本局并认输？',success:res=>{
      if(res.confirm&&gameContext.same(this,context)&&this.data.phase==='playing'&&this.data.turnId===turnId)this.submit('game.action',{action:'resign',turnId});
    }});
  },
  onXiangqiLevel(e){
    const level=e.currentTarget.dataset.level;
    if(!this.data.isHost||this.data.phase!=='finished'||!this.data.aiLevel||
       !Object.prototype.hasOwnProperty.call(AI_NAMES,level))return;
    if(level==='master'&&!this.data.masterAvailable){wx.showToast({title:'宗师需配置专业引擎',icon:'none'});return;}
    this.setData({nextAiLevel:level});
  },
  onRestart(){
    if(!this.data.isHost||this.data.phase!=='finished')return;
    const level=this.data.nextAiLevel||this.data.aiLevel;
    if(level==='master'&&!this.data.masterAvailable){wx.showToast({title:'宗师需配置专业引擎，请切换难度',icon:'none'});return;}
    this.submit('game.start',level?{aiLevel:level}:{});
  },
  onBackTap(){wx.navigateBack({fail:()=>wx.reLaunch({url:'/pages/room/room?roomId='+this.roomId})});},
  onLeaveTap(){roomExit.confirmLeave(this.roomId);},
});
