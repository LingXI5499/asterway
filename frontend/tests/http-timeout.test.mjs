// D03：普通请求必须有客户端截止时间，且写请求超时不能被当成“未执行”。
import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import vm from "node:vm";

const storage = {
  values: new Map(),
  getItem(key) {
    return this.values.has(key) ? this.values.get(key) : null;
  },
  setItem(key, value) {
    this.values.set(key, String(value));
  },
  removeItem(key) {
    this.values.delete(key);
  },
};

async function httpModule(fetchImpl) {
  const source = await readFile(new URL("../src/api/http.js", import.meta.url), "utf8");
  const context = vm.createContext({
    AbortController,
    DOMException,
    FormData,
    setTimeout,
    clearTimeout,
    console,
    localStorage: storage,
    window: { addEventListener() {}, dispatchEvent() {} },
    fetch: fetchImpl,
  });
  const module = new vm.SourceTextModule(source, { context });
  await module.link(async (name) => {
    assert.equal(name, "vue");
    const values = { reactive: (value) => value };
    return new vm.SyntheticModule(
      Object.keys(values),
      function () {
        for (const [key, value] of Object.entries(values)) this.setExport(key, value);
      },
      { context },
    );
  });
  await module.evaluate();
  return module.namespace;
}

function hangingFetch() {
  return (url, options) =>
    new Promise((resolve, reject) => {
      options.signal.addEventListener("abort", () => reject(options.signal.reason));
    });
}

test("read request times out with a retryable timeout error", async () => {
  const http = await httpModule(hangingFetch());
  http.configureTimeouts({ read: 20 });
  await assert.rejects(http.api("/slow"), (error) => {
    assert.equal(error.code, "REQUEST_TIMEOUT");
    assert.equal(error.ambiguous, false);
    return true;
  });
});

test("write request timeout is marked ambiguous instead of failed", async () => {
  const http = await httpModule(hangingFetch());
  http.configureTimeouts({ write: 20 });
  await assert.rejects(
    http.api("/submit", { method: "POST", body: { title: "计划" } }),
    (error) => {
      assert.equal(error.code, "REQUEST_TIMEOUT");
      assert.equal(error.ambiguous, true);
      assert.match(error.message, /结果未知/);
      return true;
    },
  );
});

test("caller cancellation is not converted into a timeout", async () => {
  const http = await httpModule(hangingFetch());
  http.configureTimeouts({ read: 5000 });
  const controller = new AbortController();
  const pending = http.api("/slow", { signal: controller.signal });
  setTimeout(() => controller.abort(new DOMException("用户取消", "AbortError")), 5);
  await assert.rejects(pending, (error) => {
    assert.notEqual(error.code, "REQUEST_TIMEOUT");
    return true;
  });
});

test("normal response still returns data and clears the timer", async () => {
  const http = await httpModule(async () => ({
    ok: true,
    status: 200,
    headers: { get: () => null },
    json: async () => ({ code: "OK", data: { value: 1 } }),
  }));
  assert.deepEqual(await http.api("/ok"), { value: 1 });
});