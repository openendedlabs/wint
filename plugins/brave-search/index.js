/**
 * Brave Search API provider for the DeepSeek Harness web capability seam.
 */
import z from "@deepseek-ai/schemastery";
import { credentialRef } from "@deepseek-ai/dsh-credentials";
import { WebError } from "@deepseek-ai/dsh-web";

const BRAVE_PROVIDER_ID = "brave-search";
const BRAVE_DEFAULT_BASE_URL = "https://api.search.brave.com/res/v1/web/search";

const name = "web-search-brave";
const inject = ["web", "credentials"];
const DEFAULT_API_KEY_ENV = "BRAVE_API_KEY";
const DEFAULT_THROTTLE_MS = 1500;
const DEFAULT_MAX_ATTEMPTS = 3;
const MAX_BACKOFF_MS = 30_000;
const BACKOFF_BASE_MS = 1000;

// Credential destination is fixed. No literal key, environment fallback or proxy URL.
const Config = z.object({});

// dsh 0.1.2-alpha.1 deleted `settingsNamespace`; a missing NAMED EXPORT is a
// SyntaxError at module evaluation, so the namespace is validated here instead.
const NAMESPACE_PATTERN = /^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$/;
const BRAVE_SEARCH_SETTINGS_NAMESPACE = "web-search-brave";
if (!NAMESPACE_PATTERN.test(BRAVE_SEARCH_SETTINGS_NAMESPACE)) {
  throw new TypeError(`settings namespace "${BRAVE_SEARCH_SETTINGS_NAMESPACE}" must match ${String(NAMESPACE_PATTERN)}`);
}

function resolveOptions(ctx) {
  return {
    apiKeyEnv: DEFAULT_API_KEY_ENV,
    resolveApiKey: async () => (await ctx.credentials.resolve(credentialRef(DEFAULT_API_KEY_ENV)))?.value,
    baseURL: BRAVE_DEFAULT_BASE_URL,
    throttleMs: DEFAULT_THROTTLE_MS,
    maxAttempts: DEFAULT_MAX_ATTEMPTS,
  };
}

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
  #resolveOptions;
  #limiter;
  #limiterThrottleMs;

  constructor(resolveOptions) {
    this.#resolveOptions = resolveOptions;
  }

  #getLimiter(throttleMs) {
    if (this.#limiter === void 0 || this.#limiterThrottleMs !== throttleMs) {
      this.#limiter = new RateLimiter(throttleMs);
      this.#limiterThrottleMs = throttleMs;
    }
    return this.#limiter;
  }

  available() {
    const options = this.#resolveOptions();
    return (
      ((options.apiKey?.length ?? 0) > 0 || options.resolveApiKey !== void 0) &&
      URL.canParse(options.baseURL)
    );
  }

  async search(request, signal) {
    const options = this.#resolveOptions();
    const apiKey = await this.#apiKey(options, signal);
    throwIfSearchAborted(signal);

    const url = new URL(options.baseURL);
    url.searchParams.set("q", request.query);
    url.searchParams.set("count", String(request.maxResults ?? 10));

    const limiter = this.#getLimiter(options.throttleMs);
    const maxAttempts = options.maxAttempts;
    let attempt = 0;

    while (true) {
      attempt += 1;
      await limiter.acquire(signal);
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
        if (signal?.aborted === true || isAbortError(error)) throw searchAborted(signal, error);
        throw new WebError("Brave Search transport failed", "WEB_PROVIDER_ERROR");
      }

      if (!response.ok) {
        if (response.status === 429 || response.status === 403) {
          const isQuota = isQuotaErrorHeader(response);
          const hasRetryAfter = response.headers.get("Retry-After") !== null;
          if ((isQuota || (response.status === 429 && hasRetryAfter)) && attempt < maxAttempts) {
            await sleep(backoffMs(response, attempt, signal), signal);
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
        if (signal?.aborted === true || isAbortError(error)) throw searchAborted(signal, error);
        throw new WebError("Brave Search returned an invalid response", "WEB_PROVIDER_ERROR");
      }
    }
  }

  async #apiKey(options, signal) {
    throwIfSearchAborted(signal);
    if (options.apiKey !== void 0 && options.apiKey.length > 0) return options.apiKey;
    let resolved;
    try {
      resolved = await options.resolveApiKey?.();
    } catch (error) {
      if (signal?.aborted === true || isAbortError(error)) throw searchAborted(signal, error);
      throw new WebError("Brave Search credential resolution failed", "WEB_PROVIDER_ERROR");
    }
    if (resolved !== void 0 && resolved.length > 0) return resolved;
    throw new WebError(
      `Brave Search has no API key for "${options.apiKeyEnv}"; store it via the credentials service or export it in the environment`,
      "WEB_PROVIDER_CREDENTIAL_MISSING"
    );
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
      reject(searchAborted(signal));
    };
    const cleanup = () => {
      clearTimeout(timeout);
      signal?.removeEventListener("abort", onAbort);
    };
    signal?.addEventListener("abort", onAbort, { once: true });
  });
}

function backoffMs(response, attempt, signal) {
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
  if (signal?.aborted === true) throw searchAborted(signal);
}

function searchAborted(signal, fallback) {
  return new WebError("Brave Search aborted", "WEB_ABORTED", {
    cause: signal?.aborted === true ? signal.reason : fallback,
  });
}

function isAbortError(error) {
  return error instanceof DOMException && error.name === "AbortError";
}

function apply(ctx) {
  ctx.web.registerSearchProvider(new BraveSearchProvider(() => resolveOptions(ctx)));
}

export { apply, inject, name, Config };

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
