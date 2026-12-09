// Only fixed UI decorations use these icons; user text is never transformed.
const names = new Set(['chat', 'folder', 'book', 'clock', 'bell', 'check', 'settings',
  'key', 'archive', 'chart', 'trend', 'flame', 'help', 'plus', 'paperclip', 'pencil',
  'user', 'assistant', 'star', 'code', 'bulb', 'document', 'cap']);

export function uiIcon(name) {
  if (!names.has(name)) return '';
  return `<svg class="ui-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><use href="/static/assets/ui-icons.svg#${name}"></use></svg>`;
}
