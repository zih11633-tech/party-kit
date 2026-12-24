// 幸运轮盘：选项校验、无权重随机选择与绘制几何分离，便于测试。
const MAX_OPTIONS = 50;
const MAX_OPTION_LENGTH = 40;
const RANDOM_SPACE = 0x100000000;
const TAU = Math.PI * 2;
const COLORS = ['#2f6bff', '#de725f', '#269b82', '#8b62cf', '#aa681b', '#487da4', '#b15d9e', '#617d51'];

function validateOptions(options) {
  if (!Array.isArray(options) || options.length < 2 || options.length > MAX_OPTIONS) {
    return { labels: [], error: '请添加 2～50 个选项' };
  }
  const labels = [];
  const seen = new Set();
  for (const option of options) {
    const text = String(option && option.text != null ? option.text : '').trim();
    if (!text || Array.from(text).length > MAX_OPTION_LENGTH) {
      return { labels: [], error: '每个选项需要 1～40 个字' };
    }
    const key = text.replace(/\s+/g, ' ').toLowerCase();
    if (seen.has(key)) return { labels: [], error: '请勿添加重复选项，每项概率应相同' };
    seen.add(key);
    labels.push(text);
  }
  return { labels, error: '' };
}

// 以随机的 32 位整数拒绝取样，再取余。每个索引对应恰好相同数量的整数，
// 避免直接取模带来的微小偏差；不读取选项的文本、顺序权重、历史结果等。
function uniformIndex(count, random = Math.random) {
  if (!Number.isInteger(count) || count < 2 || count > MAX_OPTIONS) {
    throw new RangeError('invalid option count');
  }
  const limit = RANDOM_SPACE - (RANDOM_SPACE % count);
  let value;
  do { value = Math.floor(random() * RANDOM_SPACE); } while (value >= limit);
  return value % count;
}

function normalizeDegrees(angle) {
  return ((angle % 360) + 360) % 360;
}

// 0 度时第 0 项扇区中心正对顶部指针，顺时针旋转到选定扇区中心。
function targetRotation(current, index, count, turns = 5) {
  const start = normalizeDegrees(current);
  const target = normalizeDegrees(-index * 360 / count);
  return start + turns * 360 + normalizeDegrees(target - start);
}

function pointerIndex(rotation, count) {
  const span = 360 / count;
  return Math.floor((normalizeDegrees(-rotation) + span / 2) / span) % count;
}

function labelForSector(text, index, count) {
  if (count > 12) return String(index + 1);
  const chars = Array.from(String(text || ''));
  const limit = count <= 5 ? 8 : 5;
  return chars.length > limit ? chars.slice(0, limit).join('') + '…' : chars.join('');
}

function drawWheel(ctx, width, height, labels, rotation) {
  if (!ctx || width <= 0 || height <= 0) return;
  ctx.clearRect(0, 0, width, height);
  if (!labels.length) return;
  const cx = width / 2;
  const cy = height / 2;
  const radius = Math.max(0, Math.min(width, height) / 2 - 5);
  if (radius <= 0) return;
  const span = TAU / labels.length;
  const rad = rotation * Math.PI / 180;
  for (let index = 0; index < labels.length; index += 1) {
    const center = -Math.PI / 2 + index * span + rad;
    ctx.beginPath();
    ctx.moveTo(cx, cy);
    ctx.arc(cx, cy, radius, center - span / 2, center + span / 2);
    ctx.closePath();
    ctx.fillStyle = COLORS[index % COLORS.length];
    ctx.fill();
    ctx.strokeStyle = '#fff';
    ctx.lineWidth = 1;
    ctx.stroke();
    // 标签跟随转盘；超过 12 项仅显示编号，完整选项见下方列表。
    const label = labelForSector(labels[index], index, labels.length);
    ctx.save();
    ctx.translate(cx + Math.cos(center) * radius * 0.66, cy + Math.sin(center) * radius * 0.66);
    ctx.rotate(center);
    ctx.fillStyle = '#fff';
    ctx.font = `600 ${labels.length > 24 ? 9 : labels.length > 12 ? 12 : 14}px sans-serif`;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(label, 0, 0, radius * 0.45);
    ctx.restore();
  }
  ctx.beginPath();
  ctx.arc(cx, cy, radius, 0, TAU);
  ctx.strokeStyle = '#d9dee8';
  ctx.lineWidth = 2;
  ctx.stroke();
  ctx.beginPath();
  ctx.arc(cx, cy, Math.min(12, radius / 5), 0, TAU);
  ctx.fillStyle = '#fff';
  ctx.fill();
  ctx.strokeStyle = '#d9dee8';
  ctx.stroke();
}

module.exports = {
  MAX_OPTIONS, MAX_OPTION_LENGTH, validateOptions, uniformIndex,
  normalizeDegrees, targetRotation, pointerIndex, drawWheel,
};
