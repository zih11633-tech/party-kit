const test=require('node:test');
const assert=require('node:assert/strict');
const storage={}, launches=[], toasts=[];
global.wx={showToast:o=>toasts.push(o.title),navigateTo:o=>launches.push(o.url),
  navigateBack:()=>launches.push('back'),showModal:o=>o.success({confirm:true}),
  showActionSheet:o=>o.success({tapIndex:0}),
  getStorageSync:k=>storage[k],setStorageSync:(k,v)=>storage[k]=v};
global.getApp=()=>({globalData:{session:null}});
let def;
global.Page=d=>def=d;
const ws=require('../../miniprogram/utils/ws');
require('../../miniprogram/pages/room/room.js');const roomDef=def;
require('../../miniprogram/pages/doudizhu/doudizhu.js');const ddDef=def;
require('../../miniprogram/pages/board/board.js');const boardDef=def;
require('../../miniprogram/pages/truth/truth.js');const truthDef=def;
function page(d){const p=Object.create(d);p.data=JSON.parse(JSON.stringify(d.data));p.setData=o=>Object.assign(p.data,o);p.onLoad({roomId:'123456'});return p;}
const host={playerId:'a',nickname:'甲',isHost:true,ready:true,online:true};
const guest={playerId:'b',nickname:'乙',ready:true,online:true};
function state(kind,extra={}){return {roomId:'123456',gameType:kind,hostId:'a',players:[host,guest],
  phase:'waiting',you:{playerId:'a',isHost:true},game:null,gameConfig:{},...extra};}
test('切换玩法保留房间号，读取各玩法配置和独立积分',async()=>{
  const p=page(roomDef);
  p.applyState(state('bomb',{gameConfig:{low:-20,high:80,truthDare:true}}));
  assert.equal(p.data.bombLow,'-20');
  const orig=ws.request,calls=[];
  ws.request=async(...args)=>{calls.push(args);return state('doudizhu',{gameConfig:{aiLevel:'inferno'},cardConfig:{aiLevel:'inferno'},scoresByGame:{blackjack:{a:3,b:-3}},roomRounds:{blackjack:1}});};
  try{
    const i=p.data.gameChoices.findIndex(x=>x.key==='doudizhu');
    p.onSwitchGame({detail:{value:i}});
    await new Promise(setImmediate);
    assert.equal(calls[0][0],'room.switch');
    assert.equal(calls[0][1].gameType,'doudizhu');
    assert.equal(p.data.roomId,'123456');
    assert.equal(p.data.doudizhuAILevel,'inferno');
    assert.equal(p.data.scoreRows[0].scores[1].value,3);
    assert.equal(p.data.roomStats[0].rounds,1);
  }finally{ws.request=orig;}
});
test('房主成员管理与非房主权限限制',async()=>{
  const p=page(roomDef),calls=[];
  const orig=ws.request;ws.request=async(...args)=>{calls.push(args);};
  try{
    p.applyState(state('bomb'));
    p.onManagePlayer({currentTarget:{dataset:{id:'b'}}});
    await new Promise(setImmediate);
    assert.equal(calls[0][0],'room.transfer');
    assert.equal(calls[0][1].playerId,'b');
    p.applyState(state('bomb',{you:{playerId:'b',isHost:false}}));
    p.onManagePlayer({currentTarget:{dataset:{id:'a'}}});
    p.onSwitchGame({detail:{value:0}});
    assert.equal(calls.length,1);
  }finally{ws.request=orig;}
});
test('保存和读取常用设置，斗地主炼狱等级随开局提交',()=>{
  const p=page(roomDef),calls=[],orig=ws.send;
  ws.send=async(...args)=>calls.push(args);
  try{
    p.applyState(state('doudizhu',{players:[host,guest,{playerId:'c',nickname:'丙',ready:true,online:true}]}));
    p.onDoudizhuLevel({currentTarget:{dataset:{level:'inferno'}}});
    p.onSavePreset();p.onDoudizhuLevel({currentTarget:{dataset:{level:'normal'}}});
    p.onLoadPreset();
    assert.equal(p.data.doudizhuAILevel,'inferno');
    p.onStartTap();
    assert.equal(calls[0][1].aiLevel,'inferno');
  }finally{ws.send=orig;}
});
test('斗地主自动理牌和提示只高亮服务端建议，不自动出牌',async()=>{
  const p=page(ddDef),orig=ws.request,calls=[];
  p.applyState(state('doudizhu',{phase:'playing',game:{stage:'cards',currentPlayerId:'a',turnId:'t',myHand:[8,0,1],landlordId:'a'}}));
  assert.deepEqual(p.data.hand.map(c=>c.id),[0,1,8]);
  p.onSortTap();assert.deepEqual(p.data.hand.map(c=>c.id),[8,1,0]);
  ws.request=async(...args)=>{calls.push(args);return {turnId:'t',action:'play',cards:[0,1]};};
  try{
    await p.onHintTap();
    assert.equal(calls[0][2].responseType,'game.hint');
    assert.deepEqual(p.data.selectedIds,[0,1]);
    assert.deepEqual(p.data.hand.filter(c=>c.selected).map(c=>c.id),[1,0]);
    ws.request=async()=>({turnId:'old',action:'play',cards:[8]});
    await p.onHintTap();assert.deepEqual(p.data.selectedIds,[0,1]);
  }finally{ws.request=orig;}
});
test('旧玩法页面遇到切换返回房间而非继续使用旧牌面',()=>{
  const before=launches.length;
  const p=page(truthDef);
  p.applyState(state('bomb'));
  p.applyState(state('bomb'));
  assert.deepEqual(launches.slice(before),['back']);
});
test('棋类请求与回应发送回合和请求编号',async()=>{
  const p=page(boardDef),orig=ws.request,calls=[];
  ws.request=async(...args)=>{calls.push(args);};
  try{
    p.applyState(state('gomoku',{phase:'playing',game:{board:Array.from({length:15},()=>Array(15).fill(null)),
      sides:{black:'a',white:'b'},turnId:'t',currentPlayerId:'a',currentSide:'black',moveCount:1,round:1,canUndo:true}}));
    p.onAgreement({currentTarget:{dataset:{kind:'undo'}}});
    await new Promise(setImmediate);
    assert.equal(calls[0][1].action,'chess.undo');
    assert.equal(calls[0][1].turnId,'t');
    p.setData({sending:false,agreement:{id:'offer',from:'b',kind:'draw'},agreementMine:false});
    p.onAgreementReply({currentTarget:{dataset:{accept:'yes'}}});
    await new Promise(setImmediate);
    assert.equal(calls[1][1].offerId,'offer');
    assert.equal(calls[1][1].accept,true);
  }finally{ws.request=orig;}
});

test('同一玩法重开后，旧切换确认弹窗不再发送操作',async()=>{
  const p=page(roomDef), orig=ws.request, modal=wx.showModal, calls=[];
  let confirm;
  wx.showModal=o=>{confirm=o.success;};
  ws.request=async(...a)=>calls.push(a);
  try {
    p.applyState(state('bomb',{gameId:'old',gameEpoch:1}));
    p.onSwitchGame({detail:{value:p.data.gameChoices.findIndex(x=>x.key==='truth')}});
    assert.equal(typeof confirm,'function');
    p.applyState(state('bomb',{gameId:'new',gameEpoch:1}));
    confirm({confirm:true});
    await new Promise(setImmediate);
    assert.equal(calls.length,0);
  } finally {ws.request=orig;wx.showModal=modal;}
});
test('斗地主提示请求携带页面对局标识，新局不采用迟到提示',async()=>{
  const p=page(ddDef), orig=ws.request;
  let resolve, args;
  const g={stage:'cards',currentPlayerId:'a',turnId:'same-turn',myHand:[8,0,1],landlordId:'a'};
  p.applyState(state('doudizhu',{phase:'playing',gameId:'old',gameEpoch:1,game:g}));
  ws.request=(...a)=>{args=a;return new Promise(r=>{resolve=r;});};
  try {
    const pending=p.onHintTap();
    assert.equal(args[1].gameId,'old');
    assert.equal(args[1].actorId,'a');
    p.applyState(state('doudizhu',{phase:'playing',gameId:'new',gameEpoch:1,game:g}));
    resolve({turnId:'same-turn',action:'play',cards:[8]});
    await pending;
    assert.deepEqual(p.data.selectedIds,[]);
  } finally {ws.request=orig;}
});
