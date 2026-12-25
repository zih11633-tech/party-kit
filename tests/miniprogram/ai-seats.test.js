const test = require('node:test');
const assert = require('node:assert/strict');
global.wx={showToast(){},navigateTo(){},navigateBack(){},reLaunch(){}};
global.getApp=()=>({globalData:{}});
let definition;
global.Page=def=>definition=def;
const ws=require('../../miniprogram/utils/ws');
require('../../miniprogram/pages/room/room');
const roomDef=definition;
require('../../miniprogram/pages/blackjack/blackjack');
const bjDef=definition;
const host={playerId:'a',nickname:'甲',ready:true,online:true,isHost:true};
const friend={playerId:'b',nickname:'乙',ready:true,online:true};
const bot={playerId:'ai',nickname:'AI 1',ready:true,online:true,bot:true};
const page=def=>{const p=Object.create(def);p.data=JSON.parse(JSON.stringify(def.data));p.setData=x=>Object.assign(p.data,x);p.roomId='123456';return p;};
const snap=(gameType,players= [host,friend],over={})=>({roomId:'123456',gameType,phase:'waiting',
  hostId:'a',you:{playerId:'a',isHost:true},players,maxPlayers:gameType==='doudizhu'?3:6,game:null,...over});

test('房主预先添加和移除牌桌机器人，按实际座位开局',async()=>{
  const p=page(roomDef),calls=[];
  p.applyState(snap('doudizhu'));
  assert.equal(p.data.canStart,false);
  const request=ws.request,send=ws.send;
  ws.request=async(type,payload,options)=>{
    calls.push([type,payload,options]);
    return snap('doudizhu',payload.botCount?[host,friend,bot]:[host,friend]);
  };
  ws.send=async(...args)=>calls.push(args);
  try {
    await p.onBotAdjust({currentTarget:{dataset:{delta:1}}});
    assert.deepEqual(calls[0],['room.configure',{botCount:1},{expectRoomId:'123456'}]);
    assert.equal(p.data.botCount,1);
    assert.equal(p.data.humanCount,2);
    assert.equal(p.data.canStart,true);
    await p.onBotAdjust({currentTarget:{dataset:{delta:-1}}});
    assert.equal(p.data.botCount,0);
    assert.equal(p.data.canStart,false);
    p.onStartTap();
    assert.equal(calls.length,2);
  } finally {ws.request=request;ws.send=send;}
});

test('虚实牌局已预设 AI 数量时保持实际人数而非重新补满',()=>{
  const p=page(roomDef),calls=[];
  p.applyState(snap('bluff',[host,friend,bot]));
  const send=ws.send;ws.send=async(...args)=>calls.push(args);
  try {
    assert.equal(p.data.canStart,true);
    p.onStartTap();
    assert.equal(calls[0][1].tableSize,3);
    assert.equal(calls[0][1].fillBots,true);
  } finally {ws.send=send;}
});

test('21 点机器人可坐庄，房间换人后保留联动与坐庄设置',()=>{
  const p=page(roomDef);
  p.applyState(snap('blackjack',[host,friend,bot],{cardConfig:{dealerMode:'random',truthDare:true}}));
  assert.equal(p.data.dealerMode,'random');
  assert.equal(p.data.blackjackTruthDare,true);
  const game=page(bjDef);
  game.applyState(snap('blackjack',[host,friend,bot],{phase:'playing',game:{
    dealerId:'ai',stage:'players',dealerCards:[1,null],hands:{a:[],b:[]},
    currentPlayerId:'b',offlineAutoIds:['b'],availableActions:[],scores:{},roundScores:{},
    turnId:'1',deadlineAt:1000,serverNow:0}}));
  assert.match(game.data.dealerName,/AI/);
  assert.equal(game.data.players.find(p=>p.playerId==='b').offlineAuto,true);
});

test('非房主、对局中和超出剩余席位均不会发送机器人设置',async()=>{
  const p=page(roomDef);
  const orig=ws.request;
  let sent=0;ws.request=async()=>{sent++;};
  try {
    const add={currentTarget:{dataset:{delta:1}}};
    p.applyState(snap('doudizhu',[host,friend,bot]));
    await p.onBotAdjust(add);
    p.applyState(snap('doudizhu',[host,friend],{you:{playerId:'b',isHost:false}}));
    await p.onBotAdjust(add);
    p.applyState(snap('doudizhu',[host,friend,bot],{phase:'playing'}));
    await p.onBotAdjust({currentTarget:{dataset:{delta:-1}}});
    assert.equal(sent,0);
  } finally {ws.request=orig;}
});
