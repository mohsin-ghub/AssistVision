// Run the rendered Capture script with deterministic DOM and network fixtures.
const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const {test} = require("node:test");
const {runInNewContext} = require("node:vm");

const html = readFileSync(0, "utf8");
const elements = new Map();
const storage = new Map([["captureEsp32Ip", "192.168.1.90"]]);
const calls = [];
const discovery = "/capture/esp32/discovery";
const stream = "/capture/esp32/stream";
const still = "/capture/esp32/still";
let poll, closePreview;
let detected = "192.168.1.41";

function element(id) {
  if (!elements.has(id)) {
    const firstOption = html.split('<select id="' + id + '">')[1]?.trim().match(/^<option value="([^"]+)"/);
    elements.set(id, {
      value: firstOption?.[1] || "",
      classList: {toggle() {}, remove() {}},
      removeAttribute() {},
      replaceChildren() {},
    });
  }
  return elements.get(id);
}

async function fetch(url, options) {
  const data = options.body ? JSON.parse(options.body) : null;
  calls.push({url, data});
  if (url === discovery) {
    assert.equal(options.cache, "no-store");
    return {ok: true, json: async () => ({fresh: !!detected, ip: detected})};
  }
  if (url === still) {
    return {ok: false, json: async () => ({error: "fixture stops after the address is sent"})};
  }
  assert.equal(url, stream);
  const frame = Buffer.concat([
    Buffer.from("--cam\r\nContent-Length: 4\r\n\r\n"), Buffer.from([0xff, 0xd8, 0xff, 0xd9]),
  ]);
  let firstFrame = true;
  const reader = {read() {
    if (firstFrame) {
      firstFrame = false;
      return Promise.resolve({value: frame, done: false});
    }
    return new Promise(resolve => {
      closePreview = () => resolve({done: true});
      options.signal.addEventListener("abort", closePreview, {once: true});
    });
  }};
  return {ok: true, body: {getReader: () => reader}};
}

async function exerciseCapture() {
  const script = html.match(/<script>\s*(\(\(\) => \{[\s\S]*?)<\/script>/)[1];
  runInNewContext(script, {
    document: {getElementById: element, querySelectorAll: () => [], hidden: false},
    window: {addEventListener() {}},
    sessionStorage: {getItem: key => storage.get(key), setItem: (key, value) => storage.set(key, value)},
    fetch, AbortController, TextDecoder, Blob, URL, Uint8Array,
    setInterval: callback => { poll = callback; },
    setTimeout: () => 1,
    clearTimeout() {},
  });
  const settle = () => new Promise(resolve => setImmediate(resolve));
  const last = () => calls.at(-1);
  const requestCount = url => calls.filter(call => call.url === url).length;
  const mode = element("esp32AddressMode");
  const manual = element("esp32Ip");
  const status = element("esp32DiscoveryStatus");
  const feed = element("feedMsg");
  const connect = () => element("esp32Connect").onclick();

  await settle();
  assert.equal(mode.value, "automatic");
  assert.equal(manual.value, "192.168.1.90");
  assert.match(status.textContent, /Recently discovered.*192\.168\.1\.41/);
  assert.equal(element("captureGlasses").disabled, true);
  detected = "192.168.1.42";
  await poll();
  assert.match(status.textContent, /192\.168\.1\.42/);

  detected = "192.168.1.43";
  const preview = connect();
  await settle();
  assert.deepEqual(calls.slice(-2), [
    {url: discovery, data: null}, {url: stream, data: {automatic: true, ip: detected}},
  ]);
  assert.match(feed.textContent, /Live preview from 192\.168\.1\.43/);
  assert.equal(element("captureGlasses").disabled, false);
  detected = "192.168.1.44";
  const lookups = requestCount(discovery);
  await poll();
  assert.equal(requestCount(discovery), lookups);
  await element("captureGlasses").onclick();
  assert.equal(last().url, still);
  assert.equal(last().data.ip, "192.168.1.43");
  assert.equal(storage.get("captureEsp32Ip"), "192.168.1.90");

  closePreview();
  await preview;
  await settle();
  assert.match(status.textContent, /192\.168\.1\.44/);
  detected = null;
  const streams = requestCount(stream);
  await connect();
  assert.equal(requestCount(stream), streams);
  assert.match(feed.textContent, /No recently discovered/);

  detected = "192.168.1.44";
  const reconnected = connect();
  await settle();
  assert.deepEqual(calls.slice(-2), [
    {url: discovery, data: null}, {url: stream, data: {automatic: true, ip: detected}},
  ]);
  element("esp32Disconnect").onclick();
  await reconnected;

  mode.value = "manual";
  mode.onchange();
  manual.value = "192.168.4.1";
  detected = "192.168.1.45";
  const manualLookups = requestCount(discovery);
  const apPreview = connect();
  await settle();
  assert.deepEqual(last(), {url: stream, data: {automatic: false, ip: "192.168.4.1"}});
  assert.equal(requestCount(discovery), manualLookups);
  assert.equal(storage.get("captureEsp32Ip"), "192.168.4.1");
  await element("captureGlasses").onclick();
  assert.equal(last().data.ip, "192.168.4.1");
  element("esp32Disconnect").onclick();
  await apPreview;
}

test("Capture discovery, reconnect, preview pinning and manual AP override", exerciseCapture);
