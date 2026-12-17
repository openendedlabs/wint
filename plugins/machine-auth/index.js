import { readFileSync, statSync } from 'node:fs';
import { timingSafeEqual } from 'node:crypto';
import z from '@deepseek-ai/schemastery';

export const name = 'agent-vm-machine-auth';
export const inject = ['connection', 'connection.authentication'];
export const Config = z.object({ tokenFile: z.string().required() });

export function apply(ctx, config) {
  const stat = statSync(config.tokenFile);
  if ((stat.mode & 0o077) !== 0 || stat.uid !== process.getuid()) {
    throw new Error('Machine credential must be private and owned by the harness account');
  }
  const token = readFileSync(config.tokenFile, 'utf8').trim();
  if (!/^[a-f0-9]{64}$/.test(token)) throw new Error('Invalid machine credential');
  const expected = Buffer.from(`Bearer ${token}`);
  const peer = ctx.connection.createPeer({ principal: { kind: 'owner' }, interactions: 'none' });
  // Source/Origin checks and all operation authorization remain DSH-owned.
  ctx.connection.authentication.register({
    authenticate(request) {
      const value = request.headers instanceof Headers
        ? request.headers.get('authorization') : request.headers.authorization;
      if (typeof value !== 'string') return undefined;
      const actual = Buffer.from(value);
      return actual.length === expected.length && timingSafeEqual(actual, expected) ? peer : undefined;
    },
  });
}
