let identity = '';
const nativeFetch = window.fetch.bind(window);
export const getAccountId = () => identity;
export const accountStorage = {
  getItem: (key: string) => localStorage.getItem(`pm-account:${identity}:${key}`),
  setItem: (key: string, value: string) => localStorage.setItem(`pm-account:${identity}:${key}`, value),
  removeItem: (key: string) => localStorage.removeItem(`pm-account:${identity}:${key}`),
};

export async function initAccountContext() {
  const r = await nativeFetch('/api/auth/session');
  const session = await r.json();
  if (!r.ok || !session.authenticated) {
    window.top!.location.href = '/';
    throw new Error('请先登录');
  }
  identity = session.account.id;
  window.fetch = async (input, options) => {
    const request = new Request(input instanceof Request ? input : new URL(String(input), location.href), options);
    const url = new URL(request.url);
    if (url.origin === location.origin && url.pathname.startsWith('/api/')) request.headers.set('X-PM-Account', identity);
    const response = await nativeFetch(request);
    if (response.status === 401) { document.body.style.visibility = 'hidden'; window.top!.location.href = '/'; }
    return response;
  };
}
