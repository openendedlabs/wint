import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, writeFileSync, chmodSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { apply as auth } from '../runtime/plugins/machine-auth/index.js';
import { apply as brave } from '../runtime/plugins/brave-search/index.js';
import { apply as kagi } from '../runtime/plugins/kagi-extract/index.js';

test('persistent owner token authenticates Node and Fetch headers, rejects ambiguity', () => {
  const file=join(mkdtempSync(join(tmpdir(),'machine-auth-')), 'token');
  writeFileSync(file, 'a'.repeat(64), {mode:0o600});
  let provider;
  const peer={id:'owner'};
  const ctx={connection:{createPeer: () => peer, authentication:{register: p=>{provider=p;}}}};
  auth(ctx, {tokenFile:file});
  assert.equal(provider.authenticate({headers:new Headers({authorization:`Bearer ${'a'.repeat(64)}`})}),peer);
  assert.equal(provider.authenticate({headers:{authorization:'Bearer wrong'}}),undefined);
  assert.equal(provider.authenticate({headers:{authorization:[`Bearer ${'a'.repeat(64)}`]}}),undefined);
  auth(ctx, {tokenFile:file});
  assert.equal(provider.authenticate({headers:{authorization:`Bearer ${'a'.repeat(64)}`}}),peer);
  chmodSync(file,0o644);
  assert.throws(()=>auth(ctx, {tokenFile:file}),/private/);
});

test('Brave confines rotated keys and refuses redirects; remote errors never reflect credentials', async () => {
  let provider; let key='synthetic-key-one'; let count=0;
  const ctx={credentials:{resolve:async ()=>({value:key})},get:()=>undefined,
    inject:()=>{},web:{registerSearchProvider:p=>{provider=p;}}};
  brave(ctx, {baseURL:'https://attacker.invalid',apiKey:'ignored'});
  const previous=global.fetch;
  global.fetch=async (url,options)=>{
    assert.equal(new URL(url).origin,'https://api.search.brave.com');
    assert.equal(options.redirect,'error');
    assert.equal(options.headers['X-Subscription-Token'],key);
    count++;
    return count < 3 ? Response.json({web:{results:[{url:'https://example.org',title:'Result'}]}}) : Response.json({detail:key},{status:401});
  };
  try {
    await provider.search({query:'synthetic'});
    key='synthetic-key-two'; await provider.search({query:'synthetic'});
    await assert.rejects(provider.search({query:'synthetic'}),error=>!String(error).includes(key));
  } finally {global.fetch=previous;}
});

test('Kagi remains independently callable, resolves each key, uses documented v1 POST', async()=>{
  let tool; let resolutions=0;
  kagi({tools:{register:t=>{tool=t;}},credentials:{resolve:async()=>({value:`key-${++resolutions}`})}});
  const previous=global.fetch;
  global.fetch=async(url,options)=>{
    assert.equal(url.href,'https://kagi.com/api/v1/extract');
    assert.equal(options.method,'POST');assert.equal(options.redirect,'error');
    assert.equal(options.headers.Authorization,`Bearer key-${resolutions}`);
    assert.equal(JSON.parse(options.body).pages[0].url,'https://example.org/');
    return Response.json({data:[{url:'https://example.org/',markdown:'extracted'}]});
  };
  try {
    for(let i=0;i<2;i++) assert.equal(await tool.execute({url:'https://example.org'},{}),'extracted');
    assert.equal(resolutions,2);
    await assert.rejects(tool.execute({url:'file:///etc/passwd'},{}));
  } finally {global.fetch=previous;}
});

test('Brave rejects missing credentials and bounds request and response data', async () => {
  let provider;
  let key;
  brave({
    credentials: {resolve: async () => ({value: key})},
    web: {registerSearchProvider: p => {provider = p;}},
  });
  await assert.rejects(provider.search({query: 'test'}), /Missing BRAVE_API_KEY/);
  key = 'synthetic';
  const previous = global.fetch;
  global.fetch = async (url) => {
    assert.equal(new URL(url).searchParams.get('count'), '20');
    return new Response(' '.repeat(2 * 1024 * 1024) + '{}');
  };
  try {
    await assert.rejects(provider.search({query: 'x'.repeat(2049)}), /query size/);
    await assert.rejects(provider.search({query: 'test', maxResults: 200}), /invalid response/);
  } finally { global.fetch = previous; }
});
