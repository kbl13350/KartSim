import { lookup } from 'node:dns/promises';
import https from 'node:https';

// Pin a public IPv4 address for this TLS request; redirects and DNS rebinding
// must never turn a user-configured provider into access to server internals.
export function publicIPv4(address) {
  const parts = address.split('.').map(Number);
  if (parts.length !== 4 || parts.some(n => !Number.isInteger(n) || n < 0 || n > 255)) return false;
  const [a, b, c] = parts;
  return !(a === 0 || a === 10 || a === 127 || a >= 224 || (a === 100 && b >= 64 && b <= 127)
    || (a === 169 && b === 254) || (a === 172 && b >= 16 && b <= 31) || (a === 192 && b === 168)
    || (a === 192 && b === 0) || (a === 192 && b === 88 && c === 99) || (a === 198 && [18, 19].includes(b))
    || (a === 198 && b === 51 && c === 100) || (a === 203 && b === 0 && c === 113));
}

export async function requestPublicModel(endpoint, headers, payload) {
  const url = new URL(endpoint);
  if (url.protocol !== 'https:' || (url.port && url.port !== '443') || url.username || url.password)
    throw new Error('模型地址必须是公网 HTTPS 的 443 端口');
  const addresses = await lookup(url.hostname, { all: true, family: 4 });
  if (!addresses.length || addresses.some(item => !publicIPv4(item.address))) throw new Error('模型地址不能访问内网');
  const pinned = addresses[0];
  return new Promise((resolve, reject) => {
    const req = https.request(url, { method: 'POST', agent: false, headers,
      lookup(_hostname, options, done) { options.all ? done(null, [pinned]) : done(null, pinned.address, pinned.family); },
    }, res => {
      const chunks = []; let length = 0;
      res.on('data', chunk => {
        length += chunk.length;
        if (length > 2 * 1024 * 1024) { res.destroy(new Error('模型响应过大')); req.destroy(); }
        else chunks.push(chunk);
      });
      res.on('error', reject);
      res.on('end', () => {
        try { resolve(new Response([204, 205, 304].includes(res.statusCode) ? null : Buffer.concat(chunks), { status: res.statusCode })); }
        catch (error) { reject(error); }
      });
    });
    const deadline = setTimeout(() => req.destroy(new Error('模型请求超时')), 60000);
    req.on('close', () => clearTimeout(deadline));
    req.on('error', reject);
    req.end(payload);
  });
}
