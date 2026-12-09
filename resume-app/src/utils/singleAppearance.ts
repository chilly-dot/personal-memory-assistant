/** Darken bright custom accents until text on white has WCAG AA contrast. */
export function singleAccent(value: unknown): string {
  if (typeof value !== 'string' || !/^#[\da-f]{6}$/i.test(value)) return '#1F4E79';
  let rgb = [1, 3, 5].map(i => parseInt(value.slice(i, i + 2), 16));
  const luminance = () => rgb.map(v => v / 255).map(v => v <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4)
    .reduce((n, v, i) => n + v * [.2126, .7152, .0722][i], 0);
  while (1.05 / (luminance() + .05) < 4.5) rgb = rgb.map(v => Math.floor(v * .9));
  return '#' + rgb.map(v => v.toString(16).padStart(2, '0')).join('').toUpperCase();
}
export function safeAvatar(value: unknown): string {
  return typeof value === 'string' && value.length <= 2800000 && /^data:image\/(?:png|jpeg);base64,[A-Za-z0-9+/=]+$/.test(value) ? value : '';
}
