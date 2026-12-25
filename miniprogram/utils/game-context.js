// 页面所见的房间、座位与局代号。异步弹窗必须保留打开时的代号。
// 旧服务端没有 gameId 时不添加字段，保持兼容。
function capture(page, state) {
  page.actionContext = state && typeof state.gameId === 'string' && state.you
    ? {roomId:state.roomId, actorId:state.you.playerId, gameId:state.gameId, gameEpoch:state.gameEpoch}
    : null;
}
function bind(page, payload) {
  return {...(page.actionContext || {}), ...payload};
}
function same(page, context) {
  return page.actionContext === context || (!page.actionContext && !context) ||
    !!(page.actionContext && context && page.actionContext.gameId===context.gameId &&
       page.actionContext.roomId===context.roomId && page.actionContext.actorId===context.actorId);
}
module.exports = {capture,bind,same};
