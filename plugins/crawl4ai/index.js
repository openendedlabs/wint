import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { WebError } from '@deepseek-ai/dsh-web';
import z from '@deepseek-ai/schemastery';

export const name = 'agent-vm-crawl4ai';
export const inject = ['web'];
export const Config = z.object({ python: z.string().required() });
export function apply(ctx, config) {
  ctx.web.registerFetchProvider({
    id: 'crawl4ai', available: () => true,
    async fetch(request, signal) {
      const url = new URL(request.url);
      if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password) {
        throw new WebError('Only HTTP(S) URLs without credentials are supported', 'WEB_PROVIDER_ERROR');
      }
      if (signal?.aborted) throw new WebError('Local extraction aborted', 'WEB_ABORTED');
      const worker = fileURLToPath(new URL('./worker.py', import.meta.url));
      return new Promise((resolve, reject) => {
        // A private process group lets timeout/cancellation kill Chromium too.
        // No shell, server, credentials, stderr logging, or automatic fallback.
        const child = spawn(config.python, [worker, url.href], {
          detached: true, stdio: ['ignore', 'pipe', 'ignore'],
        });
        let output = ''; let size = 0; let failed = false;
        const kill = () => {
          failed = true;
          if (child.pid) {
            try { process.kill(-child.pid, 'SIGKILL'); }
            catch (error) { if (error.code !== 'ESRCH') throw error; }
          }
        };
        const timer = setTimeout(kill, 25000);
        signal?.addEventListener('abort', kill, { once: true });
        const cleanup = () => {
          clearTimeout(timer);
          signal?.removeEventListener('abort', kill);
        };
        child.stdout.setEncoding('utf8');
        child.stdout.on('data', chunk => {
          size += Buffer.byteLength(chunk);
          if (size > 1024 * 1024) kill();
          else output += chunk;
        });
        child.on('error', () => {
          cleanup(); kill();
          reject(new WebError('Could not launch local extraction', 'WEB_PROVIDER_ERROR'));
        });
        child.on('close', code => {
          cleanup();
          if (failed || code !== 0) return reject(new WebError('Local extraction failed or exceeded its budget', 'WEB_PROVIDER_ERROR'));
          try { resolve(JSON.parse(output)); }
          catch { reject(new WebError('Invalid local extraction result', 'WEB_PROVIDER_ERROR')); }
        });
      });
    },
  });
}
