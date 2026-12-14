#!/usr/bin/env python3
"""Marionette 驱动：启动 Zen 打开游戏，按脚本点击并截图。

用法: drive.py <url> <outdir> <steps.json>
steps.json: [{"click":[x,y]}, {"wait":2}, {"shot":"name.png"}, {"key":"Escape"}, {"js":"..."}]
坐标是 1280x720 画布坐标，脚本自动换算到页面坐标。
"""
from __future__ import annotations

import base64
import json
import os
import socket
import subprocess
import sys
import tempfile
import time

ZEN = "/Applications/Zen.app/Contents/MacOS/zen"

PREFS = """\
user_pref("dom.compression_streams.zstd.enabled", true);
user_pref("media.autoplay.default", 0);
user_pref("media.autoplay.blocking_policy", 0);
user_pref("gfx.webrender.all", true);
user_pref("browser.shell.checkDefaultBrowser", false);
user_pref("browser.sessionstore.resume_from_crash", false);
user_pref("datareporting.policy.dataSubmissionEnabled", false);
user_pref("toolkit.telemetry.enabled", false);
user_pref("marionette.port", 2829);
user_pref("dom.webdriver.enabled", false);
user_pref("browser.aboutwelcome.enabled", false);
user_pref("browser.startup.page", 0);
"""

HOOK_JS = r"""
if (window.__drvHooked) return "already";
window.__drvHooked = true;
window.__logs = [];
const orig = {};
for (const lvl of ["debug", "info", "warn", "error", "log"]) {
  orig[lvl] = console[lvl].bind(console);
  console[lvl] = (...a) => {
    try {
      const line = a.map(x => {
        if (typeof x === "string") return x;
        if (x && typeof x === "object" && (x.name || x.message)) return `${x.name || ""}: ${x.message || ""}`;
        try { return JSON.stringify(x); } catch (e) { return String(x); }
      }).join(" ");
      window.__logs.push([performance.now() | 0, lvl, line.slice(0, 1500)]);
    } catch (e) {}
    orig[lvl](...a);
  };
}
window.__bootStatus = () => ({
  status: (document.getElementById("status") || {}).textContent || "",
  sena: typeof globalThis.__sena !== "undefined",
});
return "ok";
"""

CLICK_JS = r"""
const [gx, gy, btn] = arguments;
const cv = document.querySelector("canvas");
const r = cv.getBoundingClientRect();
const x = r.left + gx * (r.width / 1280);
const y = r.top + gy * (r.height / 720);
const b = btn | 0;
for (const type of ["pointermove", "pointerdown", "mousedown", "pointerup", "mouseup", "click"]) {
  const ev = new (type.startsWith("pointer") ? PointerEvent : MouseEvent)(type, {
    bubbles: true, cancelable: true, composed: true,
    clientX: x, clientY: y, button: b, buttons: type.includes("down") ? (b === 2 ? 2 : 1) : 0,
    pointerId: 1, isPrimary: true, pointerType: "mouse", view: window,
  });
  cv.dispatchEvent(ev);
}
for (const t of ["mousemove", "mousedown", "mouseup"]) {
  if (b === 2) {
    cv.dispatchEvent(new MouseEvent(t, { bubbles: true, cancelable: true, clientX: x, clientY: y, button: 2, buttons: t === "mousedown" ? 2 : 0, view: window }));
  }
}
return `${x|0},${y|0},b${b}`;
"""


class Marionette:
    def __init__(self, port=2829, timeout=300.0):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=timeout)
        self.sock.settimeout(timeout)
        self.buf = b""
        self.last_id = 0

    def _recv_exact(self, n):
        parts, got = [], 0
        while got < n:
            chunk = self.sock.recv(min(1 << 22, n - got))
            if not chunk:
                raise OSError("no data")
            parts.append(chunk)
            got += len(chunk)
        return b"".join(parts)

    def recv_raw(self):
        while b":" not in self.buf:
            self.buf += self._recv_exact(16)
        head, _, rest = self.buf.partition(b":")
        length = int(head)
        need = length - len(rest)
        if need > 0:
            rest += self._recv_exact(need)
        self.buf = b""
        return rest

    def connect(self):
        return json.loads(self.recv_raw())

    def send(self, name, params):
        self.last_id += 1
        body = json.dumps([0, self.last_id, name, params], separators=(",", ":"))
        self.sock.sendall(f"{len(body.encode())}:{body}".encode())
        msg = json.loads(self.recv_raw())
        if msg[0] != 1:
            raise RuntimeError(f"unexpected message {msg[:2]}")
        if msg[2]:
            raise RuntimeError(f"{name} error: {json.dumps(msg[2])[:800]}")
        return msg[3]


def main():
    url, outdir, steps_path = sys.argv[1], sys.argv[2], sys.argv[3]
    os.makedirs(outdir, exist_ok=True)
    steps = json.load(open(steps_path))
    log_path = os.path.join(outdir, "drive.log")
    logf = open(log_path, "w", buffering=1, encoding="utf-8")

    def log(msg):
        logf.write(f"[{time.strftime('%H:%M:%S')}] {msg}\n")

    prof = tempfile.mkdtemp(prefix="zen-drive-")
    open(os.path.join(prof, "user.js"), "w").write(PREFS)
    cmd = [ZEN, "-profile", prof, "-no-remote", "--marionette", "--headless", "about:blank"]
    zen = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT,
                           env={**os.environ, "MOZ_REMOTE_ALLOW_SYSTEM_ACCESS": "1"})
    try:
        m = None
        for _ in range(60):
            time.sleep(1.0)
            if zen.poll() is not None:
                raise RuntimeError(f"zen exited {zen.returncode}")
            try:
                m = Marionette()
                m.connect()
                break
            except (OSError, ValueError):
                m = None
        if m is None:
            raise RuntimeError("marionette timeout")
        log("marionette ok")
        m.send("WebDriver:NewSession", {"capabilities": {"alwaysMatch": {"acceptInsecureCerts": True}}})
        try:
            m.send("WebDriver:SetWindowRect", {"width": 1300, "height": 800, "x": 0, "y": 0})
        except RuntimeError:
            pass
        m.send("WebDriver:Navigate", {"url": url})
        log(f"nav {url}")
        for _ in range(120):
            time.sleep(1.0)
            try:
                v = m.send("WebDriver:ExecuteScript", {
                    "script": "return !!document.querySelector('canvas');", "args": []})
                if v.get("value"):
                    break
            except RuntimeError:
                pass
        m.send("WebDriver:ExecuteScript", {"script": HOOK_JS, "args": []})
        # 等进入游戏
        for i in range(240):
            time.sleep(1.0)
            try:
                st = m.send("WebDriver:ExecuteScript", {
                    "script": "return JSON.stringify(window.__bootStatus());", "args": []})
                info = json.loads(st.get("value") or "{}")
            except RuntimeError:
                continue
            if i % 5 == 0:
                log(f"boot: {info.get('status','')}")
            if info.get("sena") and "进入游戏" in info.get("status", ""):
                break
        time.sleep(2.0)

        def snap(name):
            try:
                shot = m.send("WebDriver:TakeScreenshot", {})
                data = shot.get("value")
                if isinstance(data, dict):
                    data = data.get("data")
                open(os.path.join(outdir, name), "wb").write(base64.b64decode(data.split(",")[-1]))
                log(f"shot {name}")
            except Exception as e:
                log(f"shot fail {name}: {e}")

        for step in steps:
            if "click" in step:
                x, y = step["click"][:2]
                btn = step.get("button", 0)
                # 用真实指针动作（先移动、稍停、再按下抬起），合成事件在某些菜单里
                # 不会更新 hover 状态，点了没反应。
                pos = m.send("WebDriver:ExecuteScript", {
                    "script": "const r=document.querySelector('canvas').getBoundingClientRect();"
                              "return JSON.stringify({x:r.left, y:r.top, w:r.width, h:r.height});",
                    "args": []})
                geo = json.loads(pos.get("value") or "{}")
                cx = geo.get("x", 0) + x * (geo.get("w", 1280) / 1280.0)
                cy = geo.get("y", 0) + y * (geo.get("h", 720) / 720.0)
                m.send("WebDriver:PerformActions", {"actions": [{
                    "type": "pointer", "id": "mouse", "parameters": {"pointerType": "mouse"},
                    "actions": [
                        {"type": "pointerMove", "duration": 0, "x": int(cx), "y": int(cy),
                         "origin": "viewport"},
                        {"type": "pause", "duration": 120},
                        {"type": "pointerDown", "button": btn},
                        {"type": "pause", "duration": 60},
                        {"type": "pointerUp", "button": btn},
                    ]}]})
                log(f"click {step['click']} b{btn} at {int(cx)},{int(cy)}")
            elif "sclick" in step:
                x, y = step["sclick"][:2]
                btn = step.get("button", 0)
                r = m.send("WebDriver:ExecuteScript", {"script": CLICK_JS, "args": [x, y, btn]})
                log(f"sclick {step['sclick']} b{btn} -> {r.get('value')}")
            elif "cclick" in step:
                cx, cy = step["cclick"][:2]
                btn = step.get("button", 0)
                js = """
                const [cx, cy, b] = arguments;
                const cv = document.querySelector("canvas");
                for (const type of ["pointermove", "pointerdown", "mousedown", "pointerup", "mouseup", "click"]) {
                  const ev = new (type.startsWith("pointer") ? PointerEvent : MouseEvent)(type, {
                    bubbles: true, cancelable: true, composed: true,
                    clientX: cx, clientY: cy, button: b,
                    buttons: type.includes("down") ? (b === 2 ? 2 : 1) : 0,
                    pointerId: 1, isPrimary: true, pointerType: "mouse", view: window,
                  });
                  cv.dispatchEvent(ev);
                }
                return "ok";
                """
                m.send("WebDriver:ExecuteScript", {"script": js, "args": [cx, cy, btn]})
                log(f"cclick {cx},{cy}")
            elif "cclick_js" in step:
                eid = step["cclick_js"]
                r = m.send("WebDriver:ExecuteScript", {"script": f"""
const el = document.getElementById({eid!r});
if (!el) return 'missing';
el.scrollIntoView({{block:'center'}});
const b = el.getBoundingClientRect();
const x = b.left + b.width/2, y = b.top + b.height/2;
for (const type of ["pointerdown","mousedown","pointerup","mouseup","click"]) {{
  const ev = new (type.startsWith("pointer") ? PointerEvent : MouseEvent)(type, {{
    bubbles: true, cancelable: true, composed: true,
    clientX: x, clientY: y, button: 0, buttons: type.includes("down") ? 1 : 0,
    pointerId: 1, isPrimary: true, pointerType: "mouse", view: window,
  }});
  el.dispatchEvent(ev);
}}
return `clicked @${{x|0}},${{y|0}}`;
"""})
                log(f"cclick {eid} -> {r.get('value')}")
            elif "key" in step:
                m.send("WebDriver:PerformActions", {"actions": [{
                    "type": "key", "id": "kb",
                    "actions": [
                        {"type": "keyDown", "value": step["key"]},
                        {"type": "keyUp", "value": step["key"]},
                    ]}]})
                log(f"key {step['key']}")
            elif "keydown" in step:
                m.send("WebDriver:PerformActions", {"actions": [{
                    "type": "key", "id": "kb",
                    "actions": [{"type": "keyDown", "value": step["keydown"]}]}]})
                log(f"keydown {step['keydown']}")
            elif "keyup" in step:
                m.send("WebDriver:PerformActions", {"actions": [{
                    "type": "key", "id": "kb",
                    "actions": [{"type": "keyUp", "value": step["keyup"]}]}]})
                log(f"keyup {step['keyup']}")
            elif "wait" in step:
                time.sleep(step["wait"])
            elif "shot" in step:
                snap(step["shot"])
            elif "js" in step:
                r = m.send("WebDriver:ExecuteScript", {"script": step["js"], "args": []})
                log(f"js -> {str(r.get('value'))[:400]}")
            elif "logs" in step:
                try:
                    logs = m.send("WebDriver:ExecuteScript", {
                        "script": "const L=window.__logs||[]; window.__logs=[]; return L;", "args": []})
                    for ts, lvl, line in logs.get("value", []):
                        logf.write(f"[+{ts}ms] [{lvl}] {line}\n")
                except RuntimeError as e:
                    log(f"logs err {e}")
        try:
            logs = m.send("WebDriver:ExecuteScript", {
                "script": "const L=window.__logs||[]; window.__logs=[]; return L;", "args": []})
            for ts, lvl, line in logs.get("value", []):
                logf.write(f"[+{ts}ms] [{lvl}] {line}\n")
        except RuntimeError:
            pass
    finally:
        m and m.sock.close()
        zen.terminate()
        try:
            zen.wait(timeout=10)
        except subprocess.TimeoutExpired:
            zen.kill()


if __name__ == "__main__":
    main()
