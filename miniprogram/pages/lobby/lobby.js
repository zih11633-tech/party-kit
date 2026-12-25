const ws = require('../../utils/ws');
const roomExit = require('../../utils/room-exit');

const GAMES = [
  { key: "bluff", name: "虚实牌局", desc: "暗牌吹牛、质疑揭穿，好友联机或 AI 补位", available: true },
  { key: "gomoku", name: "五子棋", desc: "自由五连，好友联机或 AI 对战", available: true },
  { key: "xiangqi", name: "中国象棋", desc: "双人对弈，规则校验与 AI 对手", available: true },
  { key: "blackjack", name: "21 点", desc: "好友联机、AI 补位与随机庄家", available: true },
  { key: "doudizhu", name: "斗地主", desc: "好友联机或 AI 补位，抢地主、加倍与积分", available: true },
  { key: 'bomb', name: '数字炸弹', desc: '轮流猜数，猜中炸弹的人输', available: true },
  { key: 'truth', name: '真心话大冒险', desc: '对局内选择题库，不重复抽题', available: true },
  { key: 'werewolf', name: '狼人杀助手', desc: '自由配置身份、随机私密发牌与计时', available: true },
];

Page({
  data: {
    nickname: '',
    gameType: 'bomb',
    roomIdInput: '',
    games: GAMES,
    loading: false,
  },

  onLoad(options) {
    if (options && options.roomId) {
      this.setData({ roomIdInput: String(options.roomId).slice(0, 6) });
    }
  },

  onShow() {
    const app = getApp();
    if (app.globalData.nickname && !this.data.nickname) {
      this.setData({ nickname: app.globalData.nickname });
    }
  },

  onWheelTap() {
    wx.navigateTo({ url: '/pages/wheel/wheel' });
  },

  onNicknameInput(e) {
    this.setData({ nickname: e.detail.value });
  },

  onRoomIdInput(e) {
    this.setData({ roomIdInput: e.detail.value.replace(/\D/g, '').slice(0, 6) });
  },

  onSelectGame(e) {
    const key = e.currentTarget.dataset.key;
    const game = GAMES.find((item) => item.key === key);
    if (!game || !game.available) {
      wx.showToast({ title: '该玩法即将开放', icon: 'none' });
      return;
    }
    this.setData({ gameType: key });
  },

  readNickname() {
    const nickname = (this.data.nickname || '').trim();
    if (!nickname) {
      wx.showToast({ title: '请先填写昵称', icon: 'none' });
      return '';
    }
    if (nickname.length > 12) {
      wx.showToast({ title: '昵称最多 12 个字', icon: 'none' });
      return '';
    }
    getApp().saveNickname(nickname);
    return nickname;
  },

  enterRoom(state, nickname) {
    getApp().saveSession({
      roomId: state.roomId,
      playerId: state.you.playerId,
      token: state.you.token,
      nickname,
    });
    wx.navigateTo({ url: `/pages/room/room?roomId=${state.roomId}` });
  },

  async onCreateTap() {
    if (this.data.loading) return;
    const nickname = this.readNickname();
    if (!nickname) return;
    this.setData({ loading: true });
    try {
      await roomExit.waitForLeave();
      await ws.connect();
      const payload = { nickname, gameType: this.data.gameType };
      const state = await ws.request('room.create', payload);
      this.enterRoom(state, nickname);
    } catch (error) {
      wx.showToast({ title: error.message || '创建房间失败', icon: 'none' });
    } finally {
      this.setData({ loading: false });
    }
  },

  async onJoinTap() {
    if (this.data.loading) return;
    const nickname = this.readNickname();
    if (!nickname) return;
    const roomId = (this.data.roomIdInput || '').trim();
    if (!/^\d{6}$/.test(roomId)) {
      wx.showToast({ title: '请输入 6 位房间号', icon: 'none' });
      return;
    }
    this.setData({ loading: true });
    try {
      await roomExit.waitForLeave();
      await ws.connect();
      const state = await ws.request('room.join', { roomId, nickname });
      this.enterRoom(state, nickname);
    } catch (error) {
      wx.showToast({ title: error.message || '加入房间失败', icon: 'none' });
    } finally {
      this.setData({ loading: false });
    }
  },
});
