const gameContext = require('../../utils/game-context');
const ws = require('../../utils/ws');
const roomExit = require('../../utils/room-exit');
const { validateRange } = require('../../utils/bomb-range');

const GAME_NAMES = {
  bluff: '虚实牌局',
  doudizhu: '斗地主',
  blackjack: '21 点',
  gomoku: '五子棋',
  xiangqi: '中国象棋',
  bomb: '数字炸弹',
  truth: '真心话大冒险',
  werewolf: '狼人杀助手',
};

// 真心话大冒险题库分类名称（仅用于房间页展示）
const TRUTH_PACK_NAMES = {
  mixed: '混合类',
  family: '家庭类',
  classmate: '同学聚会类',
  friends: '好友爽玩类',
  crush: '暧昧类',
  icebreaker: '破冰新人类',
  workplace: '职场同事类',
  couple: '情侣类',
  holiday: '节日聚会类',
};

// 各玩法对应的对局页面
const GAME_PAGES = {
  bluff: '/pages/bluff/bluff',
  doudizhu: '/pages/doudizhu/doudizhu',
  blackjack: '/pages/blackjack/blackjack',
  gomoku: '/pages/board/board',
  xiangqi: '/pages/board/board',
  bomb: '/pages/bomb/bomb',
  truth: '/pages/truth/truth',
  werewolf: '/pages/werewolf/werewolf',
};

// 处于对局中的阶段（狼人杀是 night/day/voting，数字炸弹与真心话是 playing）
const IN_GAME_PHASES = ['playing', 'night', 'day', 'voting'];
const ROLE_LIMIT = 24;
const BOARD_GAMES = ['gomoku','xiangqi'];
const GAME_CHOICES = Object.keys(GAME_NAMES).map(key=>({key,label:GAME_NAMES[key]}));
const PRESET_FIELDS = {
  bomb:['bombLow','bombHigh','bombTruthDare'],
  doudizhu:['doudizhuTruthDare','doudizhuAILevel'],
  blackjack:['dealerMode','blackjackTruthDare'],
  bluff:['bluffMode','bluffAILevel','bluffSeconds','bluffTruthDare'],
  gomoku:['boardWithAI'],
  xiangqi:['boardWithAI','aiLevel'],
  werewolf:['roleMode','hostParticipates','roleRows'],
};
function rememberedSettings(kind, config) {
  const c=config||{};
  if(kind==='bomb')return {bombLow:String(c.low===undefined?1:c.low),bombHigh:String(c.high===undefined?100:c.high),bombTruthDare:!!c.truthDare};
  if(kind==='doudizhu')return {doudizhuTruthDare:!!c.truthDare,doudizhuAILevel:c.aiLevel||'hard',fillBots:false};
  if(kind==='blackjack')return {blackjackTruthDare:!!c.truthDare,...(c.dealerMode?{dealerMode:c.dealerMode}:{})};
  if(kind==='bluff')return {bluffMode:c.mode||'reputation',bluffAILevel:c.aiLevel||'hard',bluffSeconds:c.turnSeconds||20,bluffTruthDare:!!c.truthDare,bluffFillBots:false};
  if(BOARD_GAMES.includes(kind))return {boardWithAI:!!c.fillBots,aiLevel:c.aiLevel||'normal'};
  if(kind==='werewolf')return {roleMode:c.roleConfig?'custom':(Object.keys(c).length?'classic':'custom'),
    hostParticipates:!!c.hostParticipates,roleRows:makeRows(c.roleConfig||[{name:'狼人',count:1},{name:'平民',count:1}])};
  return {};
}


function makeRows(roles) {
  return roles.map((item, index) => ({ id: index + 1, name: item.name, count: item.count }));
}

function validateRoles(data) {
  const target = Math.max(0, data.players.length - (data.hostParticipates ? 0 : 1));
  if (data.roleMode === 'classic') {
    return { roleTarget: target, roleTotal: target, roleError: target < 6 || target > 8 ? '经典规则需要 6～8 名参与者' : '' };
  }
  let total = 0;
  let error = '';
  const seen = new Set();
  for (const row of data.roleRows) {
    const name = String(row.name || '').trim();
    const countText = String(row.count).trim();
    const amount = Number(countText);
    if (!/^[1-9][0-9]*$/.test(countText) || !Number.isInteger(amount) || amount > ROLE_LIMIT) {
      error = error || '身份数量需要是 1～24 的整数';
    } else {
      total += amount;
    }
    if (!name || Array.from(name).length > 16) error = error || '身份名称需要 1～16 个字';
    if (seen.has(name.toLowerCase())) error = error || '相同身份请合并数量';
    seen.add(name.toLowerCase());
  }
  if (!data.roleRows.length) error = '请至少添加一种身份';
  if (!error && total !== target) error = '身份牌总数必须等于实际参与人数';
  return { roleTarget: target, roleTotal: total, roleError: error };
}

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
    showCardScores: false,
    completedRounds: 0,
    isHost: false,
    myPlayerId: '',
    myReady: false,
    canStart: false,
    baseCanStart: false,
    bombTruthDare: false,
    doudizhuTruthDare: false, doudizhuAILevel:'hard',
    gameChoices:GAME_CHOICES, ddLevels:['normal','hard','inferno'], roomStats:[], roundHistory:[], historyOpen:false, managementSending:false,
    aiSeatGame:false, botCount:0, humanCount:0, botSending:false,
    bluffMode: 'reputation', bluffAILevel: 'hard', bluffFillBots: false, bluffTableSize: 4,
    bluffSeatOptions: [2,3,4,5,6], bluffSecondsOptions:[10,15,20,30,45,60], bluffSeconds:20, bluffTruthDare:false,
    fillBots: false,
    boardWithAI: false,
    aiLevel: 'normal',
    masterAvailable: false,
    isBoardGame: false,
    blackjackTruthDare: false,
    dealerMode: 'ai',
    seatOptions: Array.from({length: 12}, (_, i) => i + 1),
    seatIndex: 5,
    bombLow: '1',
    bombHigh: '100',
    bombRangeError: '',
    roleMode: 'custom',
    hostParticipates: false,
    roleRows: makeRows([{ name: '狼人', count: 1 }, { name: '平民', count: 1 }]),
    roleTarget: 0,
    roleTotal: 2,
    roleError: '',
    maxPlayers: 24,
  },

  onLoad(options) {
    this.roomId = (options && options.roomId) || '';
    this.unsubscribe = null;
    this.lastPhase = '';
    this.navigating = false;
    this.roleSetupLoaded = false;
    this.bombSetupLoaded = false;
    this.dealerModePicked = false;
    this.roleRowSeq = 2;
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
      if (['ROOM_NOT_FOUND', 'NOT_IN_ROOM', 'INVALID_TOKEN'].includes(error.code)) {
        const current = app.globalData.session;
        if (current && current.roomId === session.roomId && current.token === session.token) {
          app.clearSession();
          wx.reLaunch({ url: '/pages/lobby/lobby' });
        }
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
    // 原生返回键/侧滑退出房间页也是真正离开；onHide（进入游戏/切后台）不是。
    roomExit.leaveRoom(this.roomId);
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
    gameContext.capture(this,state);
    const myPlayerId = state.you.playerId;
    const me = state.players.find((p) => p.playerId === myPlayerId);
    const othersReady = state.players
      .filter((p) => p.playerId !== state.hostId)
      .every((p) => p.ready);
    const inGame = isInGame(state.phase);
    const allOnline = state.players.every(p => p.bot || p.online !== false);

    const changedGame = this.lastGameType !== state.gameType;
    const newHost = state.you.isHost && !this.data.isHost;
    const previous = changedGame ? '' : this.lastPhase;
    const configPatch = {};
    if (changedGame) {
      this.roleSetupLoaded = this.bombSetupLoaded = this.doudizhuSetupLoaded = this.blackjackSetupLoaded = this.bluffSetupLoaded = this.aiSetupLoaded = false;
      this.dealerModePicked = false;
      this.lastGameType = state.gameType;
    }
    if ((changedGame || newHost) && state.you.isHost && !state.game && state.gameConfig) {
      Object.assign(configPatch, rememberedSettings(state.gameType, state.gameConfig));
      this.dealerModePicked = !!state.gameConfig.dealerMode;
    }
    const aiSeatGame = ['doudizhu','blackjack','bluff'].includes(state.gameType);
    const botCount = state.players.filter(p=>p.bot).length;
    const humanCount = state.players.length - botCount;
    // 结算后更换机器人会回到 waiting，服务端仍提供该牌桌上次设置。
    const saved = state.cardConfig || {};
    if (aiSeatGame && state.you.isHost && !state.game && previous !== state.phase) {
      if (state.gameType === 'doudizhu' && saved.truthDare !== undefined) configPatch.doudizhuTruthDare = !!saved.truthDare;
      if (state.gameType === 'doudizhu' && saved.aiLevel) configPatch.doudizhuAILevel = saved.aiLevel;
      if (state.gameType === 'blackjack' && saved.dealerMode) {
        configPatch.dealerMode = saved.dealerMode;
        configPatch.blackjackTruthDare = !!saved.truthDare;
        this.dealerModePicked = true;
      }
      if (state.gameType === 'bluff' && saved.mode) {
        configPatch.bluffMode = saved.mode;
        configPatch.bluffAILevel = saved.aiLevel || 'hard';
        configPatch.bluffSeconds = saved.turnSeconds || 20;
        configPatch.bluffTruthDare = !!saved.truthDare;
      }
    }
    if (state.gameType === 'werewolf' && state.you.isHost && state.roleSetup &&
      (!this.roleSetupLoaded || (state.phase === 'waiting' && previous !== 'waiting'))) {
      const setup = state.roleSetup;
      configPatch.roleMode = Array.isArray(setup.roleConfig) ? 'custom' : 'classic';
      configPatch.hostParticipates = !!setup.hostParticipates;
      if (Array.isArray(setup.roleConfig)) {
        configPatch.roleRows = makeRows(setup.roleConfig);
        this.roleRowSeq = configPatch.roleRows.length;
      }
      this.roleSetupLoaded = true;
    }
    if (state.gameType === 'bomb' && state.you.isHost && state.game &&
      (!this.bombSetupLoaded || inGame || (state.phase === 'finished' && previous !== 'finished'))) {
      configPatch.bombTruthDare = !!state.game.truthDare;
      configPatch.bombLow = String(state.game.initialLow != null ? state.game.initialLow : 1);
      configPatch.bombHigh = String(state.game.initialHigh != null ? state.game.initialHigh : 100);
      this.bombSetupLoaded = true;
    }
    if (state.gameType === 'doudizhu' && state.you.isHost && state.game &&
      (inGame || previous !== state.phase || !this.doudizhuSetupLoaded)) {
      configPatch.doudizhuTruthDare = !!state.game.truthDare;
      configPatch.doudizhuAILevel = state.game.aiLevel || 'hard';
      configPatch.fillBots = (state.game.botIds || []).length > 0;
      this.doudizhuSetupLoaded = true;
    }
    if (state.gameType === 'blackjack' && state.you.isHost && state.game &&
      (inGame || previous !== state.phase || !this.blackjackSetupLoaded)) {
      configPatch.dealerMode = state.game.dealerMode || 'ai';
      configPatch.blackjackTruthDare = !!state.game.truthDare;
      this.blackjackSetupLoaded = true;
    } else if (state.gameType === 'blackjack' && state.you.isHost && !state.game && !this.dealerModePicked) {
      configPatch.dealerMode = state.players.length > 1 ? 'random' : 'ai';
    }
    if (state.gameType === 'bluff' && state.you.isHost && state.game &&
        (inGame || previous !== state.phase || !this.bluffSetupLoaded)) {
      configPatch.bluffMode = state.game.mode || 'reputation';
      configPatch.bluffAILevel = state.game.aiLevel || 'hard';
      configPatch.bluffFillBots = (state.game.botIds || []).length > 0;
      configPatch.bluffTableSize = Math.max(2,state.players.length);
      configPatch.bluffSeconds = state.game.turnSeconds || 20;
      configPatch.bluffTruthDare = !!state.game.truthDare;
      this.bluffSetupLoaded = true;
    }
    if (aiSeatGame && state.you.isHost && !inGame &&
        (botCount !== this.data.botCount || botCount > 0 && !state.game)) {
      if (state.gameType === 'doudizhu') configPatch.fillBots = botCount > 0 && state.players.length === 3;
      if (state.gameType === 'bluff') {
        configPatch.bluffFillBots = botCount > 0;
        configPatch.bluffTableSize = Math.max(2,state.players.length);
      }
    }
    const isBoardGame = BOARD_GAMES.includes(state.gameType);
    if (isBoardGame && !state.game && botCount === 0 && this.data.botCount > 0) configPatch.boardWithAI = false;
    configPatch.masterAvailable = state.gameType === "xiangqi" && state.xiangqiMasterAvailable === true;
    if (isBoardGame && state.you.isHost && state.game) {
      configPatch.boardWithAI = (state.game.botIds || []).length > 0;
      if (state.gameType === 'xiangqi' && state.game.aiLevel &&
          (inGame || previous !== state.phase || !this.aiSetupLoaded)) {
        configPatch.aiLevel = state.game.aiLevel === "easy" ? "normal" : state.game.aiLevel;
        this.aiSetupLoaded = true;
      }
    }
    const next = {...this.data, ...configPatch};
    const baseCanStart = state.you.isHost && othersReady && allOnline && !inGame &&
      (state.gameType === 'doudizhu' ? state.players.length === 3 || next.fillBots :
        state.gameType === 'blackjack' ? state.players.length >= (next.dealerMode === 'ai' ? 1 : 2) :
        state.gameType === 'bluff' ? state.players.length >= 2 || next.bluffFillBots :
        isBoardGame ? state.players.length === 2 || (state.players.length === 1 && next.boardWithAI) : state.players.length >= 2);
    const truthPack = state.gameType === 'truth'
      ? (state.category || (state.game && state.game.pack) || 'mixed')
      : '';
    const packSuffix = truthPack && TRUTH_PACK_NAMES[truthPack] ? ` · ${TRUTH_PACK_NAMES[truthPack]}` : '';
    const showCardScores = ['doudizhu','blackjack','bluff'].includes(state.gameType);
    // 房间积分由服务端独立快照提供，game 在取消或等待时是 null。
    const cardScores = state.cardScores || (state.game && state.game.scores) || {};
    const patch = {
      roomId: state.roomId,
      roomStats:Object.keys(state.roomRounds||{}).map(kind=>({kind,name:GAME_NAMES[kind],rounds:state.roomRounds[kind]})),
      scoreRows:state.players.filter(p=>!p.bot).map(p=>({playerId:p.playerId,nickname:p.nickname,
        statText:Object.keys(state.playerStats||{}).map(kind=>{
          const stat=state.playerStats[kind][p.playerId];
          return stat&&stat.played?GAME_NAMES[kind]+' '+stat.wins+'/'+stat.played+' 胜':'';
        }).filter(Boolean).join(' · '),
        scores:['doudizhu','blackjack','bluff'].map(kind=>({kind,value:((state.scoresByGame||{})[kind]||{})[p.playerId]||0}))})),
      roundHistory:(state.roundHistory||[]).slice().reverse().map(r=>({...r,name:GAME_NAMES[r.gameType],
        resultText:({agreement:'协议和棋',werewolf:'狼人阵营获胜',villager:'好人阵营获胜',board_full:'和棋',repetition:'和棋',no_progress:'和棋'})[r.result]||r.players.filter(p=>p.won).map(p=>p.nickname).join('、')||'已结算',
        playerText:r.players.map(p=>p.nickname+(p.delta===undefined?'':(' '+(p.delta>0?'+':'')+p.delta))).join(' · ')})),
      gameType: state.gameType,
      gameName: `${GAME_NAMES[state.gameType] || '聚会玩法'}${packSuffix}`,
      phase: state.phase,
      phaseLabel: phaseText(state.phase),
      inGame,
      players: showCardScores
        ? state.players.map(p => ({...p, cardScore: Number.isFinite(cardScores[p.playerId]) ? cardScores[p.playerId] : 0}))
        : state.players,
      showCardScores,
      aiSeatGame, botCount, humanCount,
      isBoardGame,
      completedRounds: showCardScores ? (state.completedRounds || 0) : 0,
      isHost: state.you.isHost,
      myPlayerId,
      myReady: me ? me.ready : false,
      baseCanStart,
      canStart: baseCanStart,
      maxPlayers: state.maxPlayers || ({blackjack:6,doudizhu:3,bluff:6}[state.gameType] || 24),
      seatIndex: (state.maxPlayers || 6) - 1,
      hasOffline: !allOnline,
      ...configPatch,
    };
    if (state.gameType === 'bluff' && state.you.isHost) {
      const humans = state.players.filter(p=>!p.bot).length;
      if (next.bluffFillBots && next.bluffTableSize < humans) patch.bluffTableSize = Math.max(2,humans);
    }
    if (state.gameType === 'werewolf' && state.you.isHost) {
      Object.assign(patch, validateRoles(Object.assign({}, this.data, patch)));
      patch.canStart = baseCanStart && !patch.roleError;
    }
    if (state.gameType === 'bomb' && state.you.isHost) {
      const next = Object.assign({}, this.data, patch);
      patch.bombRangeError = validateRange(next.bombLow, next.bombHigh).error;
      patch.canStart = baseCanStart && !patch.bombRangeError;
    }
    this.setData(patch);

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

  async manageRoom(type,payload) {
    if(this.data.managementSending)return;
    this.setData({managementSending:true});
    try {
      const state=await ws.request(type,gameContext.bind(this,payload),{expectRoomId:this.roomId});
      if(state && state.roomId===this.roomId)this.applyState(state);
    } catch(error){showLocalError(error,'房间管理失败');}
    finally {this.setData({managementSending:false});}
  },
  onSwitchGame(e) {
    if(!this.data.isHost || this.data.managementSending)return;
    const game=GAME_CHOICES[Number(e.detail.value)];
    if(!game || game.key===this.data.gameType)return;
    const current=this.data.gameType, playing=this.data.inGame, context=this.actionContext;
    const capacity=({doudizhu:3,bluff:6,blackjack:12,gomoku:2,xiangqi:2,werewolf:24})[game.key]||9;
    if(this.data.humanCount>capacity){wx.showToast({title:'当前真人超过目标玩法人数上限',icon:'none'});return;}
    wx.showModal({title:'切换为'+game.label,content:playing?'当前未完成的一局会取消，已结算积分保留。':'保留房间号和真人，重新准备；AI 座位将移除。',
      success:res=>{if(res.confirm && this.data.isHost && this.data.gameType===current && gameContext.same(this,context))this.manageRoom('room.switch',{gameType:game.key,cancelCurrent:playing});}});
  },
  onManagePlayer(e) {
    if(!this.data.isHost || this.data.inGame || this.data.managementSending)return;
    const player=this.data.players.find(p=>p.playerId===e.currentTarget.dataset.id);
    if(!player || player.bot || player.isHost)return;
    const context=this.actionContext;
    const options=player.online===false?['移出房间']:['转让房主','移出房间'];
    wx.showActionSheet({itemList:options,success:res=>{
      const transfer=options[res.tapIndex]==='转让房主';
      wx.showModal({title:transfer?'转让房主':'移出房间',content:'确定'+(transfer?'将房主转让给':'移出')+player.nickname+'？',success:r=>{
        if(r.confirm && gameContext.same(this,context))this.manageRoom(transfer?'room.transfer':'room.kick',{playerId:player.playerId});
      }});
    }});
  },
  onHistoryToggle(){this.setData({historyOpen:!this.data.historyOpen});},
  onDoudizhuLevel(e) {
    const level=e.currentTarget.dataset.level;
    if(this.data.isHost && !this.data.inGame && ['normal','hard','inferno'].includes(level))this.setData({doudizhuAILevel:level});
  },
  onSavePreset(){
    if(!this.data.isHost || this.data.inGame)return;
    const fields=PRESET_FIELDS[this.data.gameType];
    if(!fields)return;
    const preset={};
    fields.forEach(k=>preset[k]=this.data[k]);
    wx.setStorageSync('party_preset_'+this.data.gameType,preset);
    wx.showToast({title:'已保存常用设置',icon:'success'});
  },
  onLoadPreset(){
    if(!this.data.isHost || this.data.inGame)return;
    const fields=PRESET_FIELDS[this.data.gameType];
    const saved=wx.getStorageSync('party_preset_'+this.data.gameType);
    if(!fields || !saved){wx.showToast({title:'尚未保存常用设置',icon:'none'});return;}
    const patch={};
    fields.forEach(k=>{if(Object.prototype.hasOwnProperty.call(saved,k))patch[k]=saved[k];});
    if(this.data.gameType==='bomb')this.updateBombRange(patch);
    else if(this.data.gameType==='werewolf')this.updateRoleConfig(patch);
    else if(this.data.gameType==='bluff')this.updateBluffConfig(patch);
    else if(this.data.gameType==='blackjack'||this.data.gameType==='doudizhu') {
      if(this.data.gameType==='blackjack')this.dealerModePicked=true;
      this.updateCardStart(patch);
    } else if(this.data.isBoardGame) {
      if(patch.aiLevel==='master'&&!this.data.masterAvailable)patch.aiLevel='inferno';
      const ready=this.data.players.every(p=>p.bot||p.online!==false&&(p.isHost||p.ready));
      const canStart=ready&&(this.data.players.length===2||this.data.players.length===1&&patch.boardWithAI);
      this.setData({...patch,baseCanStart:canStart,canStart});
    }
    wx.showToast({title:'已读取常用设置',icon:'success'});
  },

  onToggleReady() {
    if (this.data.isHost) return;
    ws.send('player.ready', gameContext.bind(this,{ ready: !this.data.myReady })).catch((error) => {
      wx.showToast({ title: error.message || '操作失败', icon: 'none' });
    });
  },

  updateRoleConfig(patch) {
    const next = Object.assign({}, this.data, patch);
    const validated = validateRoles(next);
    this.setData(Object.assign({}, patch, validated, { canStart: next.baseCanStart && !validated.roleError }));
  },

  onRoleModeTap(e) {
    const mode = e.currentTarget.dataset.mode;
    if (mode === 'custom' || mode === 'classic') this.updateRoleConfig({ roleMode: mode });
  },

  onHostParticipates(e) {
    this.updateRoleConfig({ hostParticipates: !!e.detail.value });
  },

  onRoleInput(e) {
    const index = Number(e.currentTarget.dataset.index);
    const field = e.currentTarget.dataset.field;
    if (!['name', 'count'].includes(field) || !this.data.roleRows[index]) return;
    const rows = this.data.roleRows.map((row, i) => i === index ? Object.assign({}, row, { [field]: e.detail.value }) : row);
    this.updateRoleConfig({ roleRows: rows });
  },

  onAddRole() {
    if (this.data.roleRows.length >= ROLE_LIMIT) return;
    this.roleRowSeq = Math.max(this.roleRowSeq || 0, ...this.data.roleRows.map(row => row.id)) + 1;
    this.updateRoleConfig({ roleRows: this.data.roleRows.concat({ id: this.roleRowSeq, name: '', count: 1 }) });
  },

  onRemoveRole(e) {
    const index = Number(e.currentTarget.dataset.index);
    this.updateRoleConfig({ roleRows: this.data.roleRows.filter((row, i) => i !== index) });
  },

  onRolePreset(e) {
    const size = Number(e.currentTarget.dataset.size);
    if (![6, 7, 8].includes(size)) return;
    const wolves = size === 8 ? 3 : 2;
    const roles = [{ name: '狼人', count: wolves }, { name: '预言家', count: 1 },
      { name: '女巫', count: 1 }, { name: '平民', count: size - wolves - 2 }];
    this.roleRowSeq = roles.length;
    this.updateRoleConfig({ roleMode: 'custom', roleRows: makeRows(roles) });
  },

  updateBombRange(patch) {
    const next = Object.assign({}, this.data, patch);
    const error = validateRange(next.bombLow, next.bombHigh).error;
    this.setData(Object.assign({}, patch, {
      bombRangeError: error, canStart: next.baseCanStart && !error,
    }));
  },

  updateCardStart(patch) {
    const next = Object.assign({},this.data,patch);
    const ready = next.players.every(p => (p.bot || p.online !== false) && (p.playerId === next.myPlayerId || p.ready));
    const count = next.players.length;
    const can = next.isHost && !next.inGame && ready &&
      (next.gameType === 'doudizhu' ? count === 3 || next.fillBots :
       next.dealerMode === 'ai' ? count >= 1 : count >= 2);
    this.setData({...patch,baseCanStart:can,canStart:can});
  },

  updateBluffConfig(patch) {
    if (!this.data.isHost || this.data.inGame) return;
    const next = {...this.data,...patch};
    const humans = next.players.filter(p=>!p.bot);
    const ready = humans.every(p=>p.online !== false && (p.playerId === next.myPlayerId || p.ready));
    const can = ready && (next.players.length >= 2 || next.bluffFillBots);
    this.setData({...patch, bluffTableSize:Math.max(2,next.bluffTableSize,humans.length),baseCanStart:can,canStart:can});
  },
  onBluffFill(e) { this.updateBluffConfig({bluffFillBots:!!e.detail.value}); },
  onBluffMode(e) { this.updateBluffConfig({bluffMode:e.currentTarget.dataset.mode}); },
  onBluffLevel(e) { this.updateBluffConfig({bluffAILevel:e.currentTarget.dataset.level}); },
  onBluffSize(e) { this.updateBluffConfig({bluffTableSize:this.data.bluffSeatOptions[Number(e.detail.value)]}); },
  onBluffSeconds(e) { this.updateBluffConfig({bluffSeconds:this.data.bluffSecondsOptions[Number(e.detail.value)]}); },
  onBluffTruth(e) { this.updateBluffConfig({bluffTruthDare:!!e.detail.value}); },

  onFillBots(e) {
    if (this.data.isHost && this.data.phase === 'waiting') this.updateCardStart({fillBots:!!e.detail.value});
  },

  onDealerMode(e) {
    const mode=e.currentTarget.dataset.mode;
    if (this.data.isHost && !this.data.inGame && ['ai','random','rotate'].includes(mode)) {
      this.dealerModePicked = true;
      this.updateCardStart({dealerMode:mode});
    }
  },

  async onBotAdjust(e) {
    if (!this.data.isHost || this.data.inGame || this.data.botSending || this.capacitySending) return;
    const delta = Number(e.currentTarget.dataset.delta);
    const count = this.data.botCount + delta;
    if (![1,-1].includes(delta) || count < 0 || count + this.data.humanCount > this.data.maxPlayers) return;
    this.setData({botSending:true});
    try {
      const state = await ws.request('room.configure', gameContext.bind(this,{botCount:count}), {expectRoomId:this.roomId});
      if (state && state.roomId===this.roomId) this.applyState(state);
    } catch(error) {
      showLocalError(error,'修改 AI 座位失败');
    } finally {
      this.setData({botSending:false});
    }
  },

  async onBlackjackCapacity(e) {
    if (!this.data.isHost || this.data.inGame || this.capacitySending || this.data.botSending) return;
    const maxPlayers = this.data.seatOptions[Number(e.detail.value)];
    if (!maxPlayers || maxPlayers < this.data.players.length) {
      wx.showToast({title:'上限不能小于当前房间人数',icon:'none'});
      return;
    }
    this.capacitySending = true;
    try {
      await ws.request('room.configure', gameContext.bind(this,{maxPlayers}), {expectRoomId:this.roomId});
    } catch (error) {
      showLocalError(error, '修改人数失败');
    } finally {
      this.capacitySending = false;
    }
  },

  onXiangqiLevel(e) {
    const level = e.currentTarget.dataset.level;
    if (this.data.gameType === 'xiangqi' && this.data.isHost && !this.data.inGame &&
        this.data.boardWithAI && ['normal','hard','inferno','master'].includes(level)) {
      if (level === 'master' && !this.data.masterAvailable) {
        wx.showToast({title:'宗师需配置专业引擎',icon:'none'});
        return;
      }
      this.setData({aiLevel:level});
    }
  },

  onBoardAIToggle(e) {
    if (!this.data.isHost || !this.data.isBoardGame || this.data.phase !== 'waiting' || this.data.players.length !== 1) return;
    const boardWithAI = !!e.detail.value;
    const canStart = boardWithAI && this.data.players.every(p => p.online !== false);
    this.setData({boardWithAI,baseCanStart:canStart,canStart});
  },

  onBlackjackTruthToggle(e) {
    if (this.data.isHost && !this.data.inGame) this.setData({blackjackTruthDare:!!e.detail.value});
  },

  onDoudizhuTruthToggle(e) {
    if (this.data.isHost && !this.data.inGame) this.setData({ doudizhuTruthDare: !!e.detail.value });
  },

  onBombTruthToggle(e) {
    if (this.data.isHost && !this.data.inGame) this.setData({ bombTruthDare: !!e.detail.value });
  },

  onBombRangeInput(e) {
    if (!this.data.isHost || this.data.inGame) return;
    const field = e.currentTarget.dataset.field;
    if (field === 'low') this.updateBombRange({ bombLow: e.detail.value });
    if (field === 'high') this.updateBombRange({ bombHigh: e.detail.value });
  },

  onBombPreset(e) {
    if (!this.data.isHost || this.data.inGame) return;
    const high = Number(e.currentTarget.dataset.high);
    if (high === 100 || high === 1000) this.updateBombRange({ bombLow: '1', bombHigh: String(high) });
  },

  onStartTap() {
    if (!this.data.isHost || this.data.inGame || this.data.botSending || this.capacitySending || this.data.managementSending) return;
    let payload = {};
    if (this.data.gameType === 'bomb') {
      const range = validateRange(this.data.bombLow, this.data.bombHigh);
      if (range.error || !this.data.baseCanStart) {
        wx.showToast({ title: range.error || '请等待所有成员准备', icon: 'none' });
        return;
      }
      payload = { low: range.low, high: range.high, truthDare: !!this.data.bombTruthDare };
    }
    if (this.data.gameType === 'doudizhu') {
      if (!this.data.baseCanStart) {
        wx.showToast({ title: '邀请好友或开启 AI 补位，等待真人玩家准备', icon: 'none' });
        return;
      }
      payload = { truthDare: !!this.data.doudizhuTruthDare, aiLevel:this.data.doudizhuAILevel };
      if (this.data.fillBots) payload.fillBots = true;
    }
    if (this.data.gameType === 'blackjack') {
      if (!this.data.baseCanStart) {
        wx.showToast({title:'真人坐庄至少两人，所有成员须在线且准备完成',icon:'none'});
        return;
      }
      payload={dealerMode:this.data.dealerMode,truthDare:!!this.data.blackjackTruthDare};
    }
    if (this.data.gameType === 'bluff') {
      if (!this.data.baseCanStart) {
        wx.showToast({title:'邀请好友或开启 AI 补位',icon:'none'});
        return;
      }
      payload = {mode:this.data.bluffMode, aiLevel:this.data.bluffAILevel, fillBots:this.data.bluffFillBots,
        tableSize:this.data.bluffTableSize, turnSeconds:this.data.bluffSeconds, truthDare:this.data.bluffTruthDare};
    }
    if (BOARD_GAMES.includes(this.data.gameType)) {
      if (!this.data.canStart) {
        wx.showToast({title:'邀请好友准备或开启 AI 对战',icon:'none'});
        return;
      }
      payload = {fillBots: this.data.players.length === 1 && this.data.boardWithAI};
      if (this.data.gameType === 'xiangqi' && this.data.boardWithAI &&
          (this.data.players.length === 1 || this.data.players.some(p=>p.bot))) {
        if (this.data.aiLevel === 'master' && !this.data.masterAvailable) {
          wx.showToast({title:'宗师需配置专业引擎，请切换难度',icon:'none'});
          return;
        }
        payload.aiLevel = this.data.aiLevel === 'easy' ? 'normal' : this.data.aiLevel;
      }
    }
    if (this.data.gameType === 'werewolf') {
      const validated = validateRoles(this.data);
      if (validated.roleError || !this.data.baseCanStart) {
        wx.showToast({ title: validated.roleError || '请等待所有成员准备', icon: 'none' });
        return;
      }
      payload = { hostParticipates: this.data.hostParticipates };
      if (this.data.roleMode === 'custom') {
        payload.roleConfig = this.data.roleRows.map(row => ({ name: row.name.trim(), count: Number(row.count) }));
      }
    }
    ws.send('game.start', gameContext.bind(this,payload)).catch((error) => {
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
    roomExit.confirmLeave(this.roomId);
  },

  onShareAppMessage() {
    return {
      title: `来一起玩${this.data.gameName}！房间号 ${this.data.roomId}`,
      path: `/pages/room/room?roomId=${this.data.roomId}`,
    };
  },
});
