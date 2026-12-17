/**
 * Brave Search API provider for the DeepSeek Harness web capability seam.
 */
import { credentialRef } from "@deepseek-ai/dsh-credentials";
import { WebError } from "@deepseek-ai/dsh-web";

const BRAVE_PROVIDER_ID = "brave-search";
const BRAVE_URL = "https://api.search.brave.com/res/v1/web/search";

const name = "web-search-brave";
const inject = ["web", "credentials"];
const MAX_ATTEMPTS = 3;
const MAX_BACKOFF_MS = 30_000;
const BACKOFF_BASE_MS = 1000;

class RateLimiter {
  #minGapMs;
  #lastEnd = 0;
  #chain = Promise.resolve();

  constructor(minGapMs) {
    this.#minGapMs = minGapMs;
  }

  acquire(signal) {
    const run = this.#chain.then(async () => {
      throwIfSearchAborted(signal);
      const now = Date.now();
      const gap = this.#lastEnd + this.#minGapMs - now;
      if (gap > 0) await sleep(gap, signal);
      return Date.now();
    });
    this.#chain = run.then(
      (at) => { this.#lastEnd = at; return at; },
      () => { this.#lastEnd = Date.now(); }
    );
    return run;
  }
}

class BraveSearchProvider {
  id = BRAVE_PROVIDER_ID;
  #credentials;
  #limiter = new RateLimiter(1500);

  constructor(credentials) {
    this.#credentials = credentials;
  }

  available() {
    return true;
  }

  async search(request, signal) {
    throwIfSearchAborted(signal);
    let apiKey;
    try {
      apiKey = (await this.#credentials.resolve(credentialRef("BRAVE_API_KEY")))?.value;
    } catch {
      throw new WebError("Brave Search credential resolution failed", "WEB_PROVIDER_ERROR");
    }
    if (!apiKey) throw new WebError("Missing BRAVE_API_KEY", "WEB_PROVIDER_CREDENTIAL_MISSING");
    if (!request.query || Buffer.byteLength(request.query) > 2048) {
      throw new WebError("Invalid Brave Search query size", "WEB_PROVIDER_ERROR");
    }
    const url = new URL(BRAVE_URL);
    url.searchParams.set("q", request.query);
    url.searchParams.set("count", String(Math.min(20, Math.max(1, request.maxResults ?? 10))));

    let attempt = 0;

    while (true) {
      attempt += 1;
      await this.#limiter.acquire(signal);
      let response;
      try {
        response = await fetch(url.toString(), {
          method: "GET",
          redirect: "error",
          headers: {
            "Accept": "application/json",
            "Accept-Encoding": "gzip",
            "X-Subscription-Token": apiKey,
            "User-Agent": "agent-vm-brave-search/0.1.0",
          },
          signal: AbortSignal.any([...(signal ? [signal] : []), AbortSignal.timeout(15000)]),
        });
      } catch (error) {
        if (signal?.aborted === true || isAbortError(error)) throw searchAborted();
        throw new WebError("Brave Search transport failed", "WEB_PROVIDER_ERROR");
      }

      if (!response.ok) {
        await response.body?.cancel().catch(() => {});
        if (response.status === 429 || response.status === 403) {
          const isQuota = isQuotaErrorHeader(response);
          const hasRetryAfter = response.headers.get("Retry-After") !== null;
          if ((isQuota || (response.status === 429 && hasRetryAfter)) && attempt < MAX_ATTEMPTS) {
            await sleep(backoffMs(response, attempt), signal);
            continue;
          }
        }
        const message = `Brave Search API error (HTTP ${response.status})`;
        throw new WebError(message, "WEB_PROVIDER_ERROR");
      }

      try {
        const data = await boundedJSON(response);
        const results = data.web?.results ?? [];
        const seen = new Set();
        const sources = [];
        for (const r of results) {
          if (!r.url || r.url.length === 0 || seen.has(r.url)) continue;
          seen.add(r.url);
          sources.push({
            url: r.url,
            ...(r.title && r.title.length > 0 ? { title: r.title } : {}),
            ...(r.description && r.description.length > 0 ? { snippet: r.description } : {}),
          });
        }
        return { sources, truncated: false };
      } catch (error) {
        if (signal?.aborted === true || isAbortError(error)) throw searchAborted();
        throw new WebError("Brave Search returned an invalid response", "WEB_PROVIDER_ERROR");
      }
    }
  }

}

function sleep(ms, signal) {
  return new Promise((resolve, reject) => {
    throwIfSearchAborted(signal);
    const timeout = setTimeout(() => {
      cleanup();
      resolve();
    }, ms);
    const onAbort = () => {
      cleanup();
      reject(searchAborted());
    };
    const cleanup = () => {
      clearTimeout(timeout);
      signal?.removeEventListener("abort", onAbort);
    };
    signal?.addEventListener("abort", onAbort, { once: true });
  });
}

function backoffMs(response, attempt) {
  const fromHeader = parseRetryAfter(response.headers.get("Retry-After"));
  const base = fromHeader ?? BACKOFF_BASE_MS * 2 ** (attempt - 1);
  return Math.min(MAX_BACKOFF_MS, Math.max(base, 1000) * (0.8 + 0.4 * Math.random()));
}

function parseRetryAfter(value) {
  if (!value) return void 0;
  const trimmed = value.trim();
  const asNumber = Number(trimmed);
  if (Number.isFinite(asNumber)) {
    if (asNumber < 1e11) return Math.max(0, asNumber * 1000);
    return Math.max(0, asNumber - Date.now());
  }
  const asDate = Date.parse(trimmed);
  if (!Number.isNaN(asDate)) return Math.max(0, asDate - Date.now());
  return void 0;
}

function isQuotaErrorHeader(response) {
  return response.headers.get("X-Ratelimit-Error") === "429";
}

function throwIfSearchAborted(signal) {
  if (signal?.aborted === true) throw searchAborted();
}

function searchAborted() {
  return new WebError("Brave Search aborted", "WEB_ABORTED");
}

function isAbortError(error) {
  return error instanceof DOMException && error.name === "AbortError";
}

function apply(ctx) {
  ctx.web.registerSearchProvider(new BraveSearchProvider(ctx.credentials));
}

export { apply, inject, name };

// Bound decompressed response size too; Content-Length alone is insufficient.
async function boundedJSON(response) {
  let value = ''; let size = 0;
  const decoder = new TextDecoder();
  for await (const chunk of response.body) {
    size += chunk.length;
    if (size > 2 * 1024 * 1024) throw new Error('Brave response too large');
    value += decoder.decode(chunk, { stream: true });
  }
  return JSON.parse(value + decoder.decode());
}
