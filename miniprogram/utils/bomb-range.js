// 数字炸弹输入校验。不要把小数、科学计数法或空字符串误解析成整数。
const MIN = -9999;
const MAX = 9999;

function readInteger(value) {
  const text = String(value == null ? '' : value).trim();
  if (!/^-?[0-9]+$/.test(text)) return null;
  const number = Number(text);
  return Number.isSafeInteger(number) ? number : null;
}

function validateRange(lowInput, highInput) {
  const low = readInteger(lowInput);
  const high = readInteger(highInput);
  if (low === null || high === null) return { error: '请输入整数区间' };
  if (low < MIN || high > MAX || low > MAX || high < MIN) {
    return { error: '范围须在 -9999 到 9999 之间' };
  }
  if (low >= high) return { error: '最小值必须小于最大值' };
  return { low, high, error: '' };
}

module.exports = { readInteger, validateRange, MIN, MAX };
