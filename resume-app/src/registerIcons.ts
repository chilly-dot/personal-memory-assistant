// Bundled, repository-owned SVG assets; user uploads never enter this registry.
const icons = import.meta.glob<string>('./assets/icons/*.svg', {
  eager: true, query: '?raw', import: 'default',
});
const namespace = 'http://www.w3.org/2000/svg';
export function registerIcons() {
  if (document.getElementById('__svg__icons__dom__')) return;
  const sprite = document.createElementNS(namespace, 'svg');
  sprite.id = '__svg__icons__dom__';
  sprite.setAttribute('aria-hidden', 'true');
  sprite.style.cssText = 'position:absolute;width:0;height:0;overflow:hidden';
  for (const [file, raw] of Object.entries(icons).sort(([a], [b]) => a.localeCompare(b))) {
    const parsed = new DOMParser().parseFromString(raw, 'image/svg+xml');
    const root = parsed.documentElement;
    if (parsed.querySelector('parsererror') || root.localName !== 'svg') throw new Error(`Invalid bundled icon: ${file}`);
    const symbol = document.createElementNS(namespace, 'symbol');
    for (const attribute of Array.from(root.attributes)) {
      if (!['id', 'width', 'height'].includes(attribute.name) && !attribute.name.startsWith('xmlns')) {
        symbol.setAttribute(attribute.name, attribute.value);
      }
    }
    symbol.id = `icon-${file.slice(file.lastIndexOf('/') + 1, -4)}`;
    for (const child of Array.from(root.childNodes)) symbol.appendChild(document.importNode(child, true));
    sprite.appendChild(symbol);
  }
  document.body.prepend(sprite);
}
registerIcons();
