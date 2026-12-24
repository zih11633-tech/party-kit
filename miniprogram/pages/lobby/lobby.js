const ws = require('../../utils/ws');

const GAMES = [
  { key: "doudizhu", name: "斗地主", desc: "三人好友房，叫地主、轮流出牌", available: true },
  { key: 'bomb', name: '数字炸弹', desc: '轮流猜数，猜中炸弹的人输', available: true },
  { key: 'truth', name: '真心话大冒险', desc: '七类题库不重复抽题，可加自定义题', available: true },
  { key: 'werewolf', name: '狼人杀助手', desc: '自由配置身份、随机私密发牌与计时', available: true },
];

// 真心话大冒险题库分类（mixed 为全部分类混合）
const TRUTH_PACKS = [
  { key: 'mixed', name: '混合类', desc: '全部分类随机混抽' },
  { key: 'family', name: '家庭类', desc: '适合和家人一起玩' },
  { key: 'classmate', name: '同学聚会类', desc: '校园回忆与同窗趣事' },
  { key: 'friends', name: '好友爽玩类', desc: '熟人局放开玩' },
  { key: 'crush', name: '暧昧类', desc: '轻松心动小互动' },
  { key: 'icebreaker', name: '破冰新人类', desc: '初次见面不尴尬' },
  { key: 'workplace', name: '职场同事类', desc: '团建与同事聚餐' },
  { key: 'couple', name: '情侣类', desc: '伴侣日常与默契' },
  { key: 'holiday', name: '节日聚会类', desc: '节日习俗与团聚' },
];

Page({
  data: {
    nickname: '',
    gameType: 'bomb',
    truthPacks: TRUTH_PACKS,
    truthCategory: 'mixed',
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

  onSelectPack(e) {
    const key = e.currentTarget.dataset.key;
    if (TRUTH_PACKS.some((item) => item.key === key)) {
      this.setData({ truthCategory: key });
    }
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
      await ws.connect();
      const payload = { nickname, gameType: this.data.gameType };
      if (this.data.gameType === 'truth') payload.category = this.data.truthCategory;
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
