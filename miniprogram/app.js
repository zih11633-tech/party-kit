App({
  globalData: {
    nickname: '',
    session: null,
  },

  onLaunch() {
    this.globalData.nickname = wx.getStorageSync('party_nickname') || '';
    const session = wx.getStorageSync('party_session');
    this.globalData.session =
      session && session.roomId && session.token ? session : null;
  },

  saveNickname(nickname) {
    this.globalData.nickname = nickname;
    wx.setStorageSync('party_nickname', nickname);
  },

  saveSession(session) {
    this.globalData.session = session;
    wx.setStorageSync('party_session', session);
  },

  clearSession() {
    this.globalData.session = null;
    wx.removeStorageSync('party_session');
  },
});
