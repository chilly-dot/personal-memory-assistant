// Keep form values compatible with Ark's runtime API, including older backends.
export function normalizeImageConfig(values) {
  const config = Object.fromEntries(Object.entries(values).map(([key, value]) =>
    [key, typeof value === 'string' ? value.trim() : value]));
  const notes = [];
  if (!config.base_url) return { config, notes };
  let address;
  try { address = new URL(config.base_url); }
  catch { throw new Error('生图 API 地址格式不正确，请填写完整的 http:// 或 https:// 地址。'); }
  if (!['http:', 'https:'].includes(address.protocol))
    throw new Error('生图 API 地址格式不正确，请填写完整的 http:// 或 https:// 地址。');
  const path = address.pathname.replace(/\/+$/, '');
  if (path.endsWith('/images/generations')) {
    address.pathname = path.slice(0, -'/images/generations'.length);
    config.base_url = address.toString().replace(/\/$/, '');
    notes.push('已将完整接口地址转换为 Base URL');
  }
  const isArk = address.hostname.startsWith('ark.') && address.hostname.endsWith('.volces.com');
  const model = (config.model || '').toLowerCase();
  if (isArk && ['doubao-seedream-5.0-lite', 'doubao-seedream-5-0-lite'].includes(model)) {
    config.model = 'doubao-seedream-5-0-260128';
    notes.push('已将 Seedream 展示名转换为模型 ID');
  } else if (isArk && ['doubao-seedream-5-0-260128', 'doubao-seedream-5-0-lite-260128'].includes(model)) {
    config.model = model;
  }
  if (isArk && ['doubao-seedream-5-0-260128', 'doubao-seedream-5-0-lite-260128'].includes(config.model)) {
    const size = config.size || '';
    if (!size || size.toLowerCase() === '1536x1024') {
      config.size = '2K'; notes.push('已将旧默认尺寸适配为 2K');
    } else if (['2K', '3K', '4K'].includes(size.toUpperCase())) {
      config.size = size.toUpperCase();
    } else {
      const match = size.match(/^([0-9]{1,6})[xX]([0-9]{1,6})$/);
      const width = Number(match?.[1]), height = Number(match?.[2]);
      if (!match || !(width * height >= 3686400 && width * height <= 16777216 && width >= height / 16 && width <= height * 16))
        throw new Error('Seedream 5.0 lite 尺寸不受支持：请选择 2K、3K、4K，或填写总像素在 3686400–16777216、宽高比在 1:16–16:1 的宽x高（如 2048x2048）。');
      config.size = `${width}x${height}`;
    }
  }
  return { config, notes };
}
