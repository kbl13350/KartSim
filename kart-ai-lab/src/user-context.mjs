import { AsyncLocalStorage } from 'node:async_hooks';
import { createHash } from 'node:crypto';
import path from 'node:path';
import { DATA } from './config.mjs';

const scope = new AsyncLocalStorage();
export const currentUser = () => scope.getStore() || 'local';
export const onlineUser = () => currentUser() !== 'local';
export const withUser = (owner, fn) => scope.run(owner, fn);
export const dataDirectory = () => onlineUser()
  ? path.join(DATA, 'users', createHash('sha256').update(currentUser()).digest('hex')) : DATA;
