const test = require('node:test');
const assert = require('node:assert/strict');

global.wx = {showToast(){},navigateTo(){},navigateBack(){},reLaunch(){}};
global.getApp = () => ({globalData:{}});
let definition;
global.Page = def => {definition=def;};
const ws = require('../../miniprogram/utils/ws');
require('../../miniprogram/pages/bluff/bluff');
const bluffDef=definition;
require('../../miniprogram/pages/room/room');
const roomDef=definition;

const pageOf = def => {
  const p=Object.create(def);
  p.data=JSON.parse(JSON.stringify(def.data));
  p.setData=patch=>Object.assign(p.data,patch);
  return p;
};
const roster = [
  {playerId:'a',nickname:'甲',ready:true,online:true,isHost:true},
  {playerId:'b',nickname:'乙',ready:true,online:true}
];
const snapshot = (game={},phase='playing',you={playerId:'a',isHost:true}) => ({
  roomId:'123456',gameType:'bluff',phase,players:roster,hostId:'a',you,
  game:{stage:'cards',mode:'reputation',target:'A',round:1,handNumber:1,turnId:'t1',
    currentPlayerId:'a',myHand:[{id:1,pattern:'A',suit:'spades'},{id:2,pattern:'J',suit:'hearts'},{id:3,pattern:'wild',joker:'big'},{id:4,pattern:'K',suit:'diamonds'}],
    handCounts:{a:4,b:5},reputation:{a:3,b:3},botIds:[],autoPlayers:[],outIds:[],
    scores:{a:0,b:0},roundScores:{a:0,b:0},deadlineAt:20000,serverNow:0,...game}
});
const event = dataset => ({currentTarget:{dataset}});

test('虚实牌局显示自己的手牌及别人暗出数量，不显示其他玩家牌面',()=>{
  const p=pageOf(bluffDef);
  p.applyState(snapshot({lastPlay:{playerId:'b',count:2}}));
  assert.deepEqual(p.data.hand.map(c=>c.label),['A','J','大王','K']);
  assert.equal(p.data.lastText,'乙 声称出 2 张A');
  assert.equal(p.data.players[1].count,5);
  assert.equal(p.data.isMyTurn,true);
});

test('最多选三张、动作携带 turnId；非本回合或托管不可出牌',()=>{
  const p=pageOf(bluffDef);const sends=[];
  const orig=ws.send;ws.send=(...args)=>{sends.push(args);return Promise.resolve();};
  try {
    p.applyState(snapshot());
    [1,2,3,4].forEach(id=>p.onCardTap(event({id})));
    assert.deepEqual(p.data.selectedIds,[1,2,3]);
    p.onPlay();
    assert.deepEqual(sends[0],['game.action',{action:'play',cards:[1,2,3],turnId:'t1'}]);
    p.applyState(snapshot({currentPlayerId:'b',turnId:'t2'}));
    p.onCardTap(event({id:1}));p.onPlay();p.onChallenge();
    assert.equal(sends.length,1);
    p.applyState(snapshot({autoPlayers:['a'],turnId:'t3'}));
    p.onCardTap(event({id:1}));
    p.onCancelAuto();
    assert.deepEqual(sends[1],['game.action',{action:'auto.cancel'}]);
  } finally {ws.send=orig;}
});

test('最后一手必须质疑或放行，倒计时结束客户端不代发动作',()=>{
  const p=pageOf(bluffDef),sends=[];
  const orig=ws.send;ws.send=(...args)=>{sends.push(args);return Promise.resolve();};
  try {
    p.applyState(snapshot({finalChoice:true,lastPlay:{playerId:'b',count:1}}));
    p.onCardTap(event({id:1}));p.onPlay();
    assert.equal(sends.length,0);
    p.onAccept();
    assert.deepEqual(sends[0],['game.action',{action:'accept',turnId:'t1'}]);
    p.applyState(snapshot({finalChoice:true,lastPlay:{playerId:'b',count:1},turnId:'t2',deadlineAt:0}));
    p.onChallenge();
    assert.equal(sends.length,1);
  } finally {ws.send=orig;}
});

test('完局败方联动可启用、抽题或跳过，非败方没有抽题权限',()=>{
  const p=pageOf(bluffDef),sends=[];
  const orig=ws.send;ws.send=(...args)=>{sends.push(args);return Promise.resolve();};
  try {
    const end={stage:'finished',winnerIds:['b'],truthDare:false,challenges:[{playerId:'a',status:'pending'}]};
    p.applyState(snapshot(end,'finished'));
    assert.equal(p.data.canChooseChallenge,false);
    p.onTruthToggle({detail:{value:true}});
    assert.deepEqual(sends[0],['game.action',{action:'challenge.toggle',enabled:true}]);
    p.applyState(snapshot({...end,truthDare:true},'finished'));
    assert.equal(p.data.canChooseChallenge,true);
    p.onChallengeChoose(event({kind:'skip'}));
    assert.deepEqual(sends[1],['game.action',{action:'challenge.choose',kind:'skip'}]);
    p.applyState(snapshot({...end,truthDare:true},'finished',{playerId:'b',isHost:false}));
    assert.equal(p.data.canChooseChallenge,false);
    p.onChallengeChoose(event({kind:'dare'}));
    assert.equal(sends.length,2);
  } finally {ws.send=orig;}
});

test('单人 AI 补位、模式、人数、倒计时与联动传到服务器',()=>{
  const p=pageOf(roomDef),sends=[];
  const orig=ws.send;ws.send=(...args)=>{sends.push(args);return Promise.resolve();};
  try {
    p.roomId='123456';
    p.applyState({...snapshot({},'waiting'),players:[roster[0]],game:null});
    assert.equal(p.data.canStart,false);
    p.onBluffFill({detail:{value:true}});
    p.onBluffMode(event({mode:'heartbeat'}));
    p.onBluffLevel(event({level:'inferno'}));
    p.onBluffSize({detail:{value:4}});
    p.onBluffSeconds({detail:{value:3}});
    p.onBluffTruth({detail:{value:true}});
    assert.equal(p.data.canStart,true);
    p.onStartTap();
    assert.deepEqual(sends[0],['game.start',{mode:'heartbeat',aiLevel:'inferno',fillBots:true,tableSize:6,turnSeconds:30,truthDare:true}]);
  } finally {ws.send=orig;}
});

test('扑克牌显示花色及大小王，质疑结算显示实际翻牌',()=>{
  const p=pageOf(bluffDef);
  p.applyState(snapshot());
  assert.deepEqual(p.data.hand.map(c=>c.suitText),['♠','♥','','♦']);
  assert.deepEqual(p.data.hand.map(c=>c.red),[false,true,true,true]);
  p.applyState(snapshot({stage:'between',lastResult:{kind:'challenge',challengerId:'a',claimantId:'b',truthful:false,
    winnerId:'a',loserIds:['b'],revealed:['Q','wild','wild'],revealedCards:[
      {pattern:'Q',suit:'clubs'},{pattern:'wild',joker:'small'},{pattern:'wild',joker:'big'}]}}));
  assert.equal(p.data.revealedText,'♣Q、小王、大王');
});
