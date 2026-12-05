#!/usr/bin/env python3
"""Zen/Firefox 探针：Marionette 直连 + gecko profiler 采集 CPU profile。

流程：
  1. 启动 Zen（headless、独立 profile、--marionette、-no-remote）
  2. 注入 console 钩子 + RAF 帧监控（>34ms 长帧 / longtask）
  3. 启动 gecko profiler（js + stackwalk，1ms 间隔）
  4. 模拟点击推进游戏，期间增量拉取日志落盘
  5. 停止 profiler，导出 profile.json（gecko 格式，可转火焰图）

用法:
    python3 tools/zenprobe.py <url> <输出目录> [点击秒数] [--headed] [--profile]
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import time

ZEN = "/Applications/Zen.app/Contents/MacOS/zen"
MARIONETTE_PORT = 2828

PREFS = """\
user_pref("dom.compression_streams.zstd.enabled", true);
user_pref("media.autoplay.default", 0);
user_pref("media.autoplay.blocking_policy", 0);
user_pref("gfx.webrender.all", true);
user_pref("browser.shell.checkDefaultBrowser", false);
user_pref("browser.sessionstore.resume_from_crash", false);
user_pref("datareporting.policy.dataSubmissionEnabled", false);
user_pref("toolkit.telemetry.enabled", false);
user_pref("marionette.port", 2828);
user_pref("dom.webdriver.enabled", false);
user_pref("browser.aboutwelcome.enabled", false);
user_pref("browser.startup.page", 0);
"""

HOOK_JS = r"""
if (window.__probeHooked) return "already";
window.__probeHooked = true;
window.__logs = [];
window.__perf = { slowframes: [], longtasks: [], spkRanges: 0, t0: performance.now() };
const orig = {};
for (const lvl of ["debug", "info", "warn", "error", "log"]) {
  orig[lvl] = console[lvl].bind(console);
  console[lvl] = (...a) => {
    try {
        const line = a.map(x => {
      if (typeof x === "string") return x;
      if (x && typeof x === "object" && (x.name || x.message)) {
        return `${x.name || ""}: ${x.message || ""}\n${String(x.stack || "").slice(0, 2000)}`;
      }
      try { return JSON.stringify(x); } catch (e) { return String(x); }
    }).join(" ");
      window.__logs.push([performance.now() | 0, lvl, line.slice(0, 2000)]);
    } catch (e) {}
    orig[lvl](...a);
  };
}
let last = performance.now();
const tick = (t) => {
  const dt = t - last; last = t;
  if (dt > 34) window.__perf.slowframes.push([Math.round(t), Math.round(dt)]);
  requestAnimationFrame(tick);
};
requestAnimationFrame(tick);
try {
  new PerformanceObserver((l) => {
    for (const e of l.getEntries())
      window.__perf.longtasks.push([Math.round(e.startTime), Math.round(e.duration)]);
  }).observe({ entryTypes: ["longtask"] });
} catch (e) {}
const of_ = window.fetch;
window.fetch = function (...args) {
  if (String(args[0] || "").includes("game.spk")) window.__perf.spkRanges++;
  return of_.apply(window, args);
};
// zstd 能力探测
window.__perf.zstd = (() => {
  try { new DecompressionStream("zstd"); return "ok"; } catch (e) { return String(e); }
})();
window.__bootStatus = () => ({
  status: (document.getElementById("status") || {}).textContent || "",
  errShown: !(document.getElementById("error-panel") || { hidden: true }).hidden,
  err: (document.getElementById("error-text") || {}).textContent || "",
  sena: typeof globalThis.__sena !== "undefined",
});
window.__perf.search = location.search; return "hooked search=" + location.search;
"""

CLICK_JS = r"""
const cv = document.querySelector("canvas");
if (!cv) return "no-canvas";
const r = cv.getBoundingClientRect();
const x = r.left + r.width / 2, y = r.top + r.height / 2;
for (const type of ["pointerdown", "mousedown", "pointerup", "mouseup", "click"]) {
  const ev = new (type.startsWith("pointer") ? PointerEvent : MouseEvent)(type, {
    bubbles: true, cancelable: true, composed: true,
    clientX: x, clientY: y, button: 0, buttons: type.includes("down") ? 1 : 0, pointerId: 1,
    isPrimary: true, pointerType: "mouse", view: window,
  });
  cv.dispatchEvent(ev);
}
return "clicked";
"""


class Marionette:
    def __init__(self, port: int = MARIONETTE_PORT, timeout: float = 300.0):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=timeout)
        self.sock.settimeout(timeout)
        self.buf = b""
        self.last_id = 0

    def _recv_exact(self, n: int) -> bytes:
        parts = []
        got = 0
        while got < n:
            chunk = self.sock.recv(min(1 << 22, n - got))
            if not chunk:
                raise OSError("no data")
            parts.append(chunk)
            got += len(chunk)
        return b"".join(parts)

    def recv_raw(self) -> bytes:
        # 读到 ':' 拿长度，再读 body
        while b":" not in self.buf:
            self.buf += self._recv_exact(16)
        head, _, rest = self.buf.partition(b":")
        length = int(head)
        need = length - len(rest)
        if need > 0:
            rest += self._recv_exact(need)
        self.buf = b""
        return rest

    def connect(self) -> dict:
        hello = json.loads(self.recv_raw())
        return hello

    def send(self, name: str, params: dict) -> dict:
        self.last_id += 1
        body = json.dumps([0, self.last_id, name, params], separators=(",", ":"))
        payload = f"{len(body.encode())}:{body}".encode()
        self.sock.sendall(payload)
        msg = json.loads(self.recv_raw())
        if msg[0] != 1:
            raise RuntimeError(f"unexpected message {msg[:2]}")
        if msg[2]:
            raise RuntimeError(f"{name} error: {json.dumps(msg[2])[:500]}")
        return msg[3]

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


def main() -> None:
    url = sys.argv[1]
    outdir = os.path.abspath(sys.argv[2])
    click_secs = float(sys.argv[3]) if len(sys.argv) > 3 and not sys.argv[3].startswith("-") else 90.0
    do_profile = "--profile" in sys.argv
    headed = "--headed" in sys.argv
    os.makedirs(outdir, exist_ok=True)
    log_path = os.path.join(outdir, "console.log")

    prof_dir = tempfile.mkdtemp(prefix="zen-probe-")
    with open(os.path.join(prof_dir, "user.js"), "w") as fh:
        fh.write(PREFS)

    cmd = [ZEN, "-profile", prof_dir, "-no-remote", "--marionette", "about:blank"]
    if not headed:
        cmd.insert(1, "--headless")
    log_file = open(log_path, "a", buffering=1, encoding="utf-8")

    def stamp():
        return f"{time.strftime('%H:%M:%S')}.{int(time.time()*1000)%1000:03d}"

    log_file.write(f"[{stamp()}] === launch zen: {' '.join(cmd)}\n")
    env = {**os.environ, "MOZ_REMOTE_ALLOW_SYSTEM_ACCESS": "1"}
    zen = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT, env=env)

    def log(msg: str):
        log_file.write(f"[{stamp()}] {msg}\n")

    try:
        # 连 Marionette（重试等待启动）
        m = None
        for _ in range(60):
            time.sleep(1.0)
            if zen.poll() is not None:
                raise RuntimeError(f"zen exited: {zen.returncode}")
            try:
                m = Marionette()
                hello = m.connect()
                break
            except (OSError, ValueError):
                m = None
        if m is None:
            raise RuntimeError("marionette connect timeout")
        log(f"marionette hello: {hello}")

        m.send("WebDriver:NewSession", {"capabilities": {"alwaysMatch": {"acceptInsecureCerts": True}}})
        log("session ok")

        # 导航到游戏
        m.send("WebDriver:Navigate", {"url": url})
        log(f"navigating {url}")

        # 等 canvas + 注入钩子（轮询）
        for i in range(300):
            time.sleep(1.0)
            try:
                has = m.send("WebDriver:ExecuteScript", {
                    "script": "return !!document.querySelector('canvas');", "args": []})
                if has.get("value"):
                    break
            except RuntimeError as e:
                if i > 20:
                    log(f"poll err: {str(e)[:200]}")
        res = m.send("WebDriver:ExecuteScript", {"script": HOOK_JS, "args": []})
        log(f"hook: {res.get('value')}")

        # gecko profiler 启动
        if do_profile:
            m.send("Marionette:SetContext", {"value": "chrome"})
            zstd = m.send("WebDriver:ExecuteScript", {
                "script": """
                    const names = Services.prefs.getChildList("dom.compression_streams").filter(n => /zstd/i.test(n));
                    const cur = {};
                    for (const n of names) {
                      try { cur[n] = Services.prefs.getBoolPref(n); } catch (e) { try { cur[n] = Services.prefs.getIntPref(n); } catch (e2) { cur[n] = "?"; } }
                    }
                    try { Services.prefs.setBoolPref("dom.compression_streams.zstd.enabled", true); cur["dom.compression_streams.zstd.enabled(forced)"] = true; } catch (e) {}
                    return JSON.stringify({names, cur});
                """,
                "args": [],
            })
            log(f"zstd prefs: {zstd.get('value')}")
            started = m.send("WebDriver:ExecuteScript", {
                "script": """
                    const [entries, interval, features, threads] = arguments;
                    try {
                      const Ci = Components.interfaces, Cc = Components.classes;
                      if (!Ci.nsIProfiler) return JSON.stringify({err: "no Ci.nsIProfiler"});
                      const p = Cc["@mozilla.org/tools/profiler;1"].getService(Ci.nsIProfiler);
                      const names = Object.getOwnPropertyNames(Ci.nsIProfiler.prototype || {}).join(",");
                      const fn = ["startProfiler","StartProfiler","startprofiler"].find(n => typeof p[n] === "function");
                      if (!fn) return JSON.stringify({names, note: "no start fn"});
                      p[fn](entries, interval, features, threads);
                      let active = null;
                      try { active = p.isProfilerActive ? p.isProfilerActive() : p.IsProfilerActive(); } catch (e) { active = "n/a"; }
                      return JSON.stringify({fn, active,
                        stop: typeof p.stopProfiler === "function" ? "stopProfiler" : (typeof p.StopProfiler === "function" ? "StopProfiler" : "none"),
                        get: typeof p.getProfileData === "function" ? "getProfileData" : (typeof p.GetProfileData === "function" ? "GetProfileData" : "none")});
                    } catch (e) { return JSON.stringify({err: String(e), stack: String(e.stack||"").slice(0,300)}); }
                """,
                "args": [20_000_000, 1.0, ["js", "stackwalk"], []],
            })
            m.send("Marionette:SetContext", {"value": "content"})
            log(f"profiler: {started.get('value')}")

        # 等待引擎 boot（解包 184MB），状态与日志增量落盘
        boot_end = time.time() + 420
        boot_ok = False
        last_log_pull = 0.0
        last_status = ""
        while time.time() < boot_end:
            time.sleep(2.0)
            try:
                st = m.send("WebDriver:ExecuteScript", {
                    "script": "return JSON.stringify(window.__bootStatus ? window.__bootStatus() : null);",
                    "args": []})
                info = json.loads(st.get("value") or "{}")
            except RuntimeError as e:
                log(f"boot poll err: {str(e)[:150]}")
                continue
            cur = info.get("status", "")
            if cur != last_status:
                last_status = cur
                log(f"boot status: {cur}")
            try:
                logs = m.send("WebDriver:ExecuteScript", {
                    "script": "const L=window.__logs||[]; window.__logs=[]; return L;", "args": []})
                for ts, lvl, line in logs.get("value", []):
                    log_file.write(f"[+{ts}ms] [{lvl}] {line}\n")
            except RuntimeError:
                pass
            if info.get("errShown"):
                log(f"BOOT FAILED: {info.get('err', '')[:800]}")
                break
            if info.get("sena") and "进入游戏" in cur:
                boot_ok = True
                log("boot ok")
                break
        log(f"boot_ok={boot_ok}")

        # 截图（视觉验证）
        def snap(name: str):
            try:
                shot = m.send("WebDriver:TakeScreenshot", {})
                data = shot.get("value") if isinstance(shot, dict) else None
                if isinstance(data, dict):
                    data = data.get("data")
                if isinstance(data, str):
                    import base64 as b64
                    open(os.path.join(outdir, name), "wb").write(b64.b64decode(data.split(",")[-1]))
                    log(f"screenshot {name}")
            except Exception as e:
                log(f"screenshot fail: {str(e)[:150]}")

        if click_secs <= 0:
            # 无点击观察模式：每 3 秒拉一次日志，不丢失早期输出。
            observe_end = time.time() + 60.0
            while time.time() < observe_end:
                time.sleep(3.0)
                try:
                    logs = m.send("WebDriver:ExecuteScript", {
                        "script": "const L=window.__logs||[]; window.__logs=[]; return L;", "args": []})
                    for ts, lvl, line in logs.get("value", []):
                        log_file.write(f"[+{ts}ms] [{lvl}] {line}\n")
                    log_file.flush()
                except RuntimeError:
                    pass
            snap("shot-noclick-boot.png")

        # 点击推进 + 增量拉日志
        n = 0
        end = time.time() + click_secs
        last_pull = time.time()
        while time.time() < end:
            try:
                r = m.send("WebDriver:ExecuteScript", {"script": CLICK_JS, "args": []})
                n += 1
                if n % 5 == 0:
                    log(f"click #{n}: {r.get('value')}")
                if n == 3:
                    snap("shot-title.png")
                if n == 30:
                    snap("shot-mid.png")
            except RuntimeError as e:
                log(f"click err: {str(e)[:200]}")
                time.sleep(1)
            time.sleep(1.2)
            if time.time() - last_pull > 5.0:
                last_pull = time.time()
                try:
                    logs = m.send("WebDriver:ExecuteScript", {
                        "script": "const L=window.__logs||[]; window.__logs=[]; return L;", "args": []})
                    for ts, lvl, line in logs.get("value", []):
                        log_file.write(f"[+{ts}ms] [{lvl}] {line}\n")
                except RuntimeError as e:
                    log(f"log pull err: {str(e)[:200]}")
        log(f"clicks done n={n}")

        # 最终日志拉取 + perf
        logs = m.send("WebDriver:ExecuteScript", {
            "script": "const L=window.__logs||[]; window.__logs=[]; return L;", "args": []})
        for ts, lvl, line in logs.get("value", []):
            log_file.write(f"[+{ts}ms] [{lvl}] {line}\n")
        perf = m.send("WebDriver:ExecuteScript", {
            "script": "return JSON.stringify(window.__perf);", "args": []})
        open(os.path.join(outdir, "perf.json"), "w").write(perf.get("value", "{}"))
        try:
            p = json.loads(perf.get("value", "{}"))
            sf = p.get("slowframes", [])
            if sf:
                dts = sorted(d for _, d in sf)
                log(f"perf: slowframes={len(dts)} p50={dts[len(dts)//2]}ms "
                    f"p90={dts[int(len(dts)*0.9)]}ms max={dts[-1]}ms longtasks={len(p.get('longtasks', []))} "
                    f"spkRanges={p.get('spkRanges')} zstd={p.get('zstd')}")
        except Exception:
            pass

        # 停 profiler 导出
        if do_profile:
            m.send("Marionette:SetContext", {"value": "chrome"})
            try:
                prof = m.send("WebDriver:ExecuteAsyncScript", {
                    "script": """
                        const done = arguments[arguments.length - 1];
                        const p = Components.classes["@mozilla.org/tools/profiler;1"].getService(Components.interfaces.nsIProfiler);
                        const get = p.getProfileDataAsync || p.getProfileData || p.GetProfileData;
                        Promise.resolve(get.call(p)).then(
                            (v) => done(typeof v === "string" ? v : JSON.stringify(v)),
                            (e) => done("ERR:" + (e && (e.message || e))));
                    """,
                    "args": [],
                    "scriptTimeout": 240000})
            except Exception as e:
                log(f"async profile export failed ({str(e)[:120]}), falling back to sync getProfileData")
                prof = m.send("WebDriver:ExecuteScript", {
                    "script": """
                        const p = Components.classes["@mozilla.org/tools/profiler;1"].getService(Components.interfaces.nsIProfiler);
                        const get = p.getProfileData || p.GetProfileData;
                        return get.call(p);
                    """, "args": []})
            m.send("WebDriver:ExecuteScript", {
                "script": """
                    const p = Components.classes["@mozilla.org/tools/profiler;1"].getService(Components.interfaces.nsIProfiler);
                    const stop = p.stopProfiler || p.StopProfiler;
                    stop.call(p); return "stopped:" + !!stop;
                """, "args": []})
            m.send("Marionette:SetContext", {"value": "content"})
            raw = prof.get("value", "")
            path = os.path.join(outdir, "profile.json")
            data = raw if isinstance(raw, dict) else json.loads(raw or "{}")
            with open(path, "w") as fh:
                json.dump(data, fh)
            log(f"profile saved {os.path.getsize(path):,} bytes -> {path}")
        m.close()
    finally:
        log_file.close()
        zen.terminate()
        try:
            zen.wait(5)
        except subprocess.TimeoutExpired:
            zen.kill()
    print("done")


if __name__ == "__main__":
    main()
