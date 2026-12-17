import { credentialRef } from '@deepseek-ai/dsh-credentials';
import { defineTool } from '@deepseek-ai/dsh-tools';

export const name = 'agent-vm-kagi-extract';
export const inject = ['tools', 'credentials'];
export function apply(ctx) {
  ctx.tools.register(defineTool({
    name: 'kagi_extract', environment: 'independent',
    description: 'Extract a public URL using hosted Kagi Extract. Sends this URL to Kagi; call when local extraction is insufficient.',
    parameters: { url: { type: 'string', required: true } },
    output: {
      schema: { type: 'string' },
      render: (_args, value) => [{ type: 'text', text: value }],
    },
    timeoutMs: 30000,
    isConcurrencySafe: () => true,
    async execute(args, exec) {
      const url = new URL(args.url);
      if (url.protocol !== 'https:' || url.username || url.password) throw new Error('Invalid extraction URL');
      const key = await ctx.credentials.resolve(credentialRef('KAGI_API_KEY'));
      if (!key?.value) throw new Error('KAGI_API_KEY is missing');
      const target = new URL('https://kagi.com/api/v1/extract');
      const response = await fetch(target, {
        method: 'POST', redirect: 'error', headers: { Authorization: `Bearer ${key.value}`, 'Content-Type': 'application/json' },
        body: JSON.stringify({ pages: [{ url: url.href }], timeout: 10, format: 'json' }),
        signal: AbortSignal.any([...(exec.signal ? [exec.signal] : []), AbortSignal.timeout(25000)]),
      }).catch(() => { throw new Error('Kagi extraction transport failed'); });
      // Do not surface remote error bodies: they can reflect request headers.
      if (!response.ok) throw new Error(`Kagi extraction failed (HTTP ${response.status})`);
      let text = '';
      let bytes = 0;
      const decoder = new TextDecoder();
      for await (const chunk of response.body) {
        bytes += chunk.length;
        if (bytes > 2 * 1024 * 1024) throw new Error('Kagi response too large');
        text += decoder.decode(chunk, { stream: true });
      }
      let data;
      try { data = JSON.parse(text + decoder.decode()); }
      catch { throw new Error('Kagi returned an invalid response'); }
      if (data.errors?.length || !data.data?.[0]?.markdown) throw new Error('Kagi returned no extraction content');
      return data.data[0].markdown.slice(0, 200000);
    },
  }));
}
