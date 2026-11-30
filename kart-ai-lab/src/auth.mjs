import { randomBytes } from 'node:crypto';

const fail = (message, status = 401) => Object.assign(new Error(message), { status });
export function createAuth({ publicOrigin = process.env.KART_AI_PUBLIC_ORIGIN || '',
  authOrigin = process.env.KART_AI_AUTH_ORIGIN || 'http://127.0.0.1:8787' } = {}) {
  const origin = publicOrigin ? new URL(publicOrigin).origin : '';
  if (origin && !origin.startsWith('https://')) throw new Error('线上训练台必须使用 HTTPS');
  const sessions = new Map();
  async function verify(token, req) {
    if (!/^[A-Za-z0-9_-]{43}$/.test(token || '')) throw fail('请先登录 KartSim 网页版，再打开训练台');
    let response;
    try { response = await fetch(`${authOrigin}/api/account`, { redirect: 'error',
      signal: AbortSignal.timeout(5000), headers: { Authorization: `Bearer ${token}`,
        ...(origin ? { 'X-Forwarded-For': req.headers['x-forwarded-for'] || req.socket.remoteAddress,
          'X-Forwarded-Proto': 'https', 'X-Forwarded-Host': new URL(origin).host } : {}) } }); }
    catch { throw fail('账号服务暂时不可用，请稍后重试', 503); }
    if (!response.ok) { await response.body?.cancel(); throw fail('登录已过期或账号无权访问，请返回游戏重新登录', response.status === 403 ? 403 : 401); }
    const { account } = await response.json();
    if (!account || typeof account.username !== 'string' || !account.username) throw fail('账号验证失败');
    return { owner: `account:${account.username}`, name: String(account.nickname || account.username) };
  }
  return {
    online: !!origin, origin,
    checkRequest(req) {
      const host = req.headers.host || '';
      if (origin ? host !== new URL(origin).host : !/^(127\.0\.0\.1|localhost|\[::1\])(:\d+)?$/.test(host))
        throw fail(origin ? '访问域名不正确' : '仅允许本机访问', 403);
      if (req.headers.origin && req.headers.origin !== (origin || `http://${host}`)) throw fail('拒绝跨站请求', 403);
      if (req.headers['sec-fetch-site'] === 'cross-site') throw fail('拒绝跨站请求', 403);
      if (req.method !== 'GET' && (req.headers['x-kart-ai'] !== '1' || req.method !== 'POST')) throw fail('拒绝跨站或不支持的请求', 403);
    },
    async exchange(req, res) {
      const token = /^Bearer (.+)$/.exec(req.headers.authorization || '')?.[1];
      const user = await verify(token, req);
      for (const [id, session] of sessions) if (session.expires < Date.now()) sessions.delete(id);
      if (sessions.size >= 2000) throw fail('在线会话已满，请稍后再试', 503);
      const id = randomBytes(32).toString('hex');
      sessions.set(id, { token, user, expires: Date.now() + 8 * 60 * 60 * 1000 });
      res.setHeader('Set-Cookie', `kart_ai_session=${id}; Path=/ai-lab/; HttpOnly; Secure; SameSite=Strict; Max-Age=28800`);
      return { name: user.name };
    },
    async identify(req) {
      if (!origin) return { owner: 'local', name: '本机' };
      const id = /(?:^|;\s*)kart_ai_session=([a-f0-9]{64})(?:;|$)/.exec(req.headers.cookie || '')?.[1];
      const session = sessions.get(id);
      if (!session || session.expires < Date.now()) { sessions.delete(id); throw fail('请先登录 KartSim 网页版，再打开训练台'); }
      const user = await verify(session.token, req);
      if (user.owner !== session.user.owner) { sessions.delete(id); throw fail('账号已变更，请重新打开训练台'); }
      return user;
    },
    close() { sessions.clear(); },
  };
}
