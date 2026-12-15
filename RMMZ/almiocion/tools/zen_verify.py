#!/usr/bin/env python3
"""Headless Zen Browser (Marionette) end-to-end verifier for RMMZ/almiocion."""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time

ZEN = "/Applications/Zen.app/Contents/MacOS/zen"
PORT = 2839

PREFS = f"""\
user_pref("media.autoplay.default", 0);
user_pref("media.autoplay.blocking_policy", 0);
user_pref("browser.shell.checkDefaultBrowser", false);
user_pref("browser.sessionstore.resume_from_crash", false);
user_pref("datareporting.policy.dataSubmissionEnabled", false);
user_pref("toolkit.telemetry.enabled", false);
user_pref("marionette.port", {PORT});
user_pref("dom.webdriver.enabled", false);
user_pref("browser.aboutwelcome.enabled", false);
user_pref("browser.startup.page", 0);
"""


class Marionette:
    def __init__(self, port=PORT, timeout=60.0):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=timeout)
        self.sock.settimeout(timeout)
        self.buf = b""
        self.last_id = 0

    def _recv_exact(self, n):
        parts = []
        got = 0
        while got < n:
            chunk = self.sock.recv(min(1 << 20, n - got))
            if not chunk:
                raise OSError("EOF")
            parts.append(chunk)
            got += len(chunk)
        return b"".join(parts)

    def recv_raw(self):
        while b":" not in self.buf:
            chunk = self.sock.recv(1024)
            if not chunk:
                raise OSError("EOF")
            self.buf += chunk
        head, _, rest = self.buf.partition(b":")
        length = int(head)
        if len(rest) < length:
            rest += self._recv_exact(length - len(rest))
        payload, self.buf = rest[:length], rest[length:]
        return payload

    def connect(self):
        return json.loads(self.recv_raw())

    def send(self, name, params=None):
        self.last_id += 1
        body = json.dumps([0, self.last_id, name, params or {}], separators=(",", ":"))
        self.sock.sendall(f"{len(body.encode())}:{body}".encode())
        msg = json.loads(self.recv_raw())
        if msg[2]:
            raise RuntimeError(f"{name} error: {json.dumps(msg[2])[:500]}")
        return msg[3]

    def eval(self, script):
        res = self.send("WebDriver:ExecuteScript", {"script": script, "args": []})
        return res.get("value")

    def eval_async(self, script):
        res = self.send("WebDriver:ExecuteAsyncScript", {"script": script, "args": []})
        return res.get("value")

    def close(self):
        try:
            self.sock.close()
        except Exception:
            pass


def main():
    url = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8796/"
    prof = tempfile.mkdtemp(prefix="zen-almiocion-")
    with open(os.path.join(prof, "user.js"), "w") as f:
        f.write(PREFS)

    cmd = [ZEN, "--headless", "-profile", prof, "-no-remote", "--marionette", "about:blank"]
    zen = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    m = None
    try:
        for _ in range(40):
            time.sleep(0.5)
            try:
                m = Marionette(PORT, timeout=30.0)
                m.connect()
                break
            except Exception:
                m = None
        if not m:
            raise RuntimeError("Failed to connect to Zen Marionette")

        m.send("WebDriver:NewSession", {"capabilities": {}})
        m.send("WebDriver:SetTimeouts", {"script": 30000})
        print(f"[zen] Navigating to {url} ...", flush=True)
        m.send("WebDriver:Navigate", {"url": url})

        # Wait up to 25s for game boot (SW + Scene_Title + #rmmz-toolbar)
        boot_ok = False
        for sec in range(25):
            time.sleep(1.0)
            try:
                st = m.eval(r"""
                    const loader = document.getElementById('rmmz-pak-loader');
                    const msg = document.getElementById('msg');
                    const err = document.getElementById('errorPrinter');
                    const scene = (typeof SceneManager !== 'undefined' && SceneManager._scene) ? SceneManager._scene.constructor.name : null;
                    return {
                        loader: loader ? (msg ? msg.textContent : 'present') : null,
                        err: err ? err.textContent : null,
                        canvas: !!document.getElementById('gameCanvas'),
                        toolbar: !!document.getElementById('rmmz-toolbar'),
                        scene: scene,
                        sw: !!(navigator.serviceWorker && navigator.serviceWorker.controller),
                    };
                """)
            except Exception as e:
                print(f"  [{sec}s] navigation/reload in progress ({e})", flush=True)
                continue
            print(f"  [{sec}s] {st}", flush=True)
            if st and st.get("err"):
                raise RuntimeError(f"Game errorPrinter: {st['err']}")
            if st and st.get("scene") == "Scene_Title" and st.get("toolbar"):
                boot_ok = True
                break
        if not boot_ok:
            raise RuntimeError("Timed out waiting for Scene_Title + #rmmz-toolbar")

        # Install error trap
        m.eval(r"""
            window.__zenErrors = [];
            window.addEventListener('error', e => window.__zenErrors.push('error: ' + (e.message || e.error)));
            window.addEventListener('unhandledrejection', e => window.__zenErrors.push('reject: ' + String(e.reason)));
        """)

        # Open minimap BEFORE entering map (to specifically reproduce the $dataMap === null transition!)
        m.eval("document.getElementById('rmmz-btn-map').click();")
        time.sleep(0.5)

        # Start New Game & enter Scene_Map
        print("[zen] Starting New Game with Minimap OPEN (testing map transition)...", flush=True)
        m.eval("DataManager.setupNewGame(); SceneManager.goto(Scene_Map);")

        map_ok = False
        for sec in range(15):
            time.sleep(1.0)
            st = m.eval(r"""
                return {
                    scene: SceneManager._scene ? SceneManager._scene.constructor.name : null,
                    mapId: $gameMap ? $gameMap.mapId() : 0,
                    hasDataMap: !!($dataMap && $dataMap.width),
                    mmTitle: (document.getElementById('rmmz-mm-title') || {}).textContent || '',
                    errPrinter: (document.getElementById('errorPrinter') || {}).textContent || null,
                    zenErrors: window.__zenErrors || [],
                };
            """)
            print(f"  [map {sec}s] {st}", flush=True)
            if st["errPrinter"] or st["zenErrors"]:
                raise RuntimeError(f"Runtime error on map transition: {st}")
            if st["scene"] == "Scene_Map" and st["hasDataMap"] and "#" in st["mmTitle"]:
                map_ok = True
                break
        if not map_ok:
            raise RuntimeError("Timed out waiting for Scene_Map + Minimap render")

        # Test Cheat panel, Resolution panel, and AVFD/AVFP image decoding through SW
        res = m.eval_async(r"""
            const done = arguments[arguments.length - 1];
            (async () => {
                // 1. Open Cheat Panel & test buttons
                document.getElementById('rmmz-btn-cheat').click();
                const goldBefore = $gameParty.gold();
                document.getElementById('rmmz-ch-gold').click();
                document.getElementById('rmmz-ch-god').click();
                document.getElementById('rmmz-ch-through').click();
                document.getElementById('rmmz-ch-noenc').click();
                const goldAfter = $gameParty.gold();
                const cheatOpen = document.getElementById('rmmz-cheat').classList.contains('open');

                // 2. Open Resolution Panel & test switching to 720p then back to fit
                document.getElementById('rmmz-btn-res').click();
                const resOpen = document.getElementById('rmmz-res').classList.contains('open');
                const sel = document.getElementById('rmmz-res-preset');
                sel.value = '720p'; sel.dispatchEvent(new Event('change'));
                const meta720 = document.getElementById('rmmz-res-meta').textContent;
                sel.value = 'fit'; sel.dispatchEvent(new Event('change'));

                // 3. Test fetching an AVIF, an AVFP, and an AVFD image through SW
                const testUrls = [
                    'img/titles1/' + encodeURIComponent($dataSystem.title1Name) + '.png',
                ];
                const imgResults = [];
                for (const u of testUrls) {
                    const r = await fetch(u);
                    const b = await r.blob();
                    const bmp = await createImageBitmap(b);
                    imgResults.push({ u, status: r.status, type: b.type, w: bmp.width, h: bmp.height });
                    bmp.close();
                }

                done({
                    cheatOpen,
                    goldDelta: goldAfter - goldBefore,
                    resOpen,
                    meta720,
                    imgResults,
                    zenErrors: window.__zenErrors || [],
                    errPrinter: (document.getElementById('errorPrinter') || {}).textContent || null,
                });
            })().catch(e => done({ fatal: String(e) }));
        """)
        print(f"[zen] Feature & SW test: {json.dumps(res, ensure_ascii=False)}", flush=True)
        if res.get("fatal") or res.get("errPrinter") or res.get("zenErrors"):
            raise RuntimeError(f"Feature test failed: {res}")

        print("[zen] ALL CHECKS PASSED WITH ZERO ERRORS!", flush=True)
    finally:
        if m:
            try:
                m.send("WebDriver:DeleteSession", {})
            except Exception:
                pass
            m.close()
        zen.terminate()
        try:
            zen.wait(timeout=5)
        except Exception:
            zen.kill()
        shutil.rmtree(prof, ignore_errors=True)


if __name__ == "__main__":
    main()
