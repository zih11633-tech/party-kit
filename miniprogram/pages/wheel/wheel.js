const {
  MAX_OPTIONS, MAX_OPTION_LENGTH, validateOptions, uniformIndex,
  normalizeDegrees, targetRotation, drawWheel,
} = require('../../utils/wheel');

const STORAGE_KEY = 'party_wheel_options_v1';
const DEFAULT_OPTIONS = ['火锅', '烧烤', '日料', '西餐'];
const SPIN_DURATION = 3200;

function makeRows(labels) {
  return labels.map((text, i) => ({ id: i + 1, text }));
}

function probabilityText(count) {
  if (count < 2) return '至少需要两个选项';
  return `每项概率 1/${count}（约 ${Number((100 / count).toFixed(2))}%）`;
}

Page({
  data: {
    options: makeRows(DEFAULT_OPTIONS),
    maxOptions: MAX_OPTIONS,
    maxLength: MAX_OPTION_LENGTH,
    error: '',
    probability: probabilityText(DEFAULT_OPTIONS.length),
    spinning: false,
    selected: '',
    selectedIndex: -1,
    canvasUnavailable: false,
  },

  onLoad() {
    this.rotation = 0;
    this.spin = null;
    this.frame = null;
    this.canvasContext = null;
    this.closed = false;
    let labels = DEFAULT_OPTIONS.slice();
    try {
      const saved = wx.getStorageSync(STORAGE_KEY);
      if (Array.isArray(saved) && saved.length >= 2 && saved.length <= MAX_OPTIONS &&
          saved.every(item => typeof item === 'string' && Array.from(item).length <= MAX_OPTION_LENGTH)) {
        labels = saved;
      }
    } catch (error) {
      // 本机存储不可用时仍可正常使用。
    }
    this.nextId = labels.length + 1;
    this.setOptions(makeRows(labels), false);
  },

  onReady() {
    // 2D canvas 保持高分辨率；动画直接重绘画布，避免每帧 setData。
    try {
      wx.createSelectorQuery().select('#wheelCanvas')
        .fields({ node: true, size: true }).exec((result) => {
          if (this.closed) return;
          const info = result && result[0];
          if (!info || !info.node || !info.width || !info.height) {
            this.setData({ canvasUnavailable: true });
            return;
          }
          try {
            const canvas = info.node;
            const ctx = canvas.getContext('2d');
            let dpr = 1;
            try { dpr = (wx.getWindowInfo ? wx.getWindowInfo() : wx.getSystemInfoSync()).pixelRatio || 1; } catch (error) {}
            canvas.width = Math.round(info.width * dpr);
            canvas.height = Math.round(info.height * dpr);
            ctx.scale(dpr, dpr);
            this.canvasContext = ctx;
            this.canvasWidth = info.width;
            this.canvasHeight = info.height;
            this.redraw();
          } catch (error) {
            this.setData({ canvasUnavailable: true });
          }
        });
    } catch (error) {
      this.setData({ canvasUnavailable: true });
    }
  },

  onHide() {
    // 退到后台时收束为已选中的结果，避免回来后产生第二次随机选择。
    if (this.spin) this.completeSpin();
  },

  onUnload() {
    this.closed = true;
    this.clearFrame();
    this.spin = null;
    this.canvasContext = null;
  },

  clearFrame() {
    if (this.frame != null) clearTimeout(this.frame);
    this.frame = null;
  },

  previewLabels() {
    return this.data.options.map((option, index) => String(option.text || '').trim() || `选项 ${index + 1}`);
  },

  redraw() {
    if (!this.canvasContext) return;
    try {
      drawWheel(this.canvasContext, this.canvasWidth, this.canvasHeight, this.previewLabels(), this.rotation);
    } catch (error) {
      this.canvasContext = null;
      this.setData({ canvasUnavailable: true });
    }
  },

  setOptions(options, persist = true) {
    if (this.data.spinning) return;
    const validated = validateOptions(options);
    this.rotation = 0;
    this.setData({
      options,
      error: validated.error,
      probability: validated.error ? '' : probabilityText(options.length),
      selected: '',
      selectedIndex: -1,
    }, () => this.redraw());
    if (persist) {
      try { wx.setStorageSync(STORAGE_KEY, options.map(item => item.text)); } catch (error) {}
    }
  },

  onOptionInput(e) {
    const index = Number(e.currentTarget.dataset.index);
    if (!Number.isInteger(index) || !this.data.options[index] || this.data.spinning) return;
    const text = String(e.detail.value);
    this.setOptions(this.data.options.map((option, i) => i === index ? Object.assign({}, option, { text }) : option));
  },

  onAddOption() {
    if (this.data.spinning || this.data.options.length >= MAX_OPTIONS) return;
    this.setOptions(this.data.options.concat({ id: this.nextId++, text: '' }));
  },

  onRemoveOption(e) {
    if (this.data.spinning || this.data.options.length <= 2) return;
    const index = Number(e.currentTarget.dataset.index);
    if (!Number.isInteger(index) || !this.data.options[index]) return;
    this.setOptions(this.data.options.filter((option, i) => i !== index));
  },

  onClearOptions() {
    if (this.data.spinning) return;
    wx.showModal({
      title: '清空选项',
      content: '删除现有选项，重新开始编辑？',
      success: (res) => {
        if (res.confirm && !this.data.spinning && !this.closed) {
          this.nextId = 3;
          this.setOptions(makeRows(['', '']));
        }
      },
    });
  },

  onSpin() {
    if (this.data.spinning || this.spin || this.closed) return;
    const validated = validateOptions(this.data.options);
    if (validated.error) {
      this.setData({ error: validated.error });
      return;
    }
    const index = uniformIndex(validated.labels.length);
    const start = normalizeDegrees(this.rotation);
    this.spin = {
      index,
      label: validated.labels[index],
      start,
      end: targetRotation(start, index, validated.labels.length),
      since: Date.now(),
    };
    this.setData({ spinning: true, selected: '', selectedIndex: -1 });
    this.animateSpin();
  },

  animateSpin() {
    if (!this.spin || this.closed) return;
    const progress = Math.min(1, Math.max(0, (Date.now() - this.spin.since) / SPIN_DURATION));
    if (progress >= 1) {
      this.completeSpin();
      return;
    }
    const eased = 1 - Math.pow(1 - progress, 4);
    this.rotation = this.spin.start + (this.spin.end - this.spin.start) * eased;
    this.redraw();
    this.frame = setTimeout(() => this.animateSpin(), 16);
  },

  completeSpin() {
    this.clearFrame();
    if (!this.spin || this.closed) return;
    const { end, label, index } = this.spin;
    this.spin = null;
    this.rotation = normalizeDegrees(end);
    this.redraw();
    this.setData({ spinning: false, selected: label, selectedIndex: index });
  },
});
