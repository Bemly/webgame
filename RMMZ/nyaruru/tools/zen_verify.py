#!/usr/bin/env python3
"""Headless Zen Browser (Marionette) end-to-end verifier for RMMZ/nyaruru."""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ZEN = "/Applications/Zen.app/Contents/MacOS/zen"
MARIONETTE_PORT = 2841
HTTP_PORT = 8792
ROOT = Path("/Users/bemly/Projects/webgame/RMMZ/nyaruru")

PREFS = f"""\
user_pref("media.autoplay.default", 0);
user_pref("media.autoplay.blocking_policy", 0);
user_pref("browser.shell.checkDefaultBrowser", false);
user_pref("browser.sessionstore.resume_from_crash", false);
user_pref("datareporting.policy.dataSubmissionEnabled", false);
user_pref("toolkit.telemetry.enabled", false);
user_pref("marionette.port", {MARIONETTE_PORT});
user_pref("dom.webdriver.enabled", false);
user_pref("browser.aboutwelcome.enabled", false);
user_pref("browser.startup.page", 0);
"""


class Marionette:
    def __init__(self, port=MARIONETTE_PORT, timeout=60.0):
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
        return json.loads(self.recv_raw().decode("utf-8"))

    def cmd(self, name, params=None):
        self.last_id += 1
        mid = self.last_id
        msg = json.dumps([0, mid, name, params or {}]).encode("utf-8")
        self.sock.sendall(f"{len(msg)}:".encode("ascii") + msg)
        while True:
            resp = json.loads(self.recv_raw().decode("utf-8"))
            if resp[0] == 1 and resp[1] == mid:
                if resp[2] is not None:
                    raise RuntimeError(f"Marionette error on {name}: {resp[2]}")
                return resp[3]

    def js(self, script, args=None):
        res = self.cmd("WebDriver:ExecuteScript", {"script": script, "args": args or []})
        return res.get("value")

    def screenshot(self, out_path: Path):
        import base64
        res = self.cmd("WebDriver:TakeScreenshot", {"full": False})
        out_path.write_bytes(base64.b64decode(res["value"]))

    def close(self):
        try:
            self.cmd("WebDriver:DeleteSession")
        except Exception:
            pass
        self.sock.close()


def main():
    srv_log_file = tempfile.NamedTemporaryFile(mode="w+", prefix="nyaruru_srv_", suffix=".log", delete=False)
    srv = subprocess.Popen(
        [sys.executable, str(ROOT / "web/server.py"), "--dir", str(ROOT / "dist-pak"), "--port", str(HTTP_PORT)],
        stdout=subprocess.DEVNULL, stderr=srv_log_file, text=True,
    )
    prof = tempfile.mkdtemp(prefix="zen_nyaruru_")
    zen_proc = None
    try:
        time.sleep(1.0)
        Path(prof, "user.js").write_text(PREFS, encoding="utf-8")
        zen_proc = subprocess.Popen(
            [ZEN, "--headless", "--marionette", "--profile", prof, "--no-remote"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        m = None
        for _ in range(40):
            try:
                m = Marionette(MARIONETTE_PORT, timeout=30.0)
                m.connect()
                break
            except Exception:
                time.sleep(0.5)
        if m is None:
            raise RuntimeError("Could not connect to Zen Marionette")

        m.cmd("WebDriver:NewSession", {"capabilities": {}})
        m.cmd("WebDriver:Navigate", {"url": f"http://127.0.0.1:{HTTP_PORT}/"})

        # Wait up to 45s for SceneManager to reach Scene_Title (or detect error)
        last_state = None
        for sec in range(45):
            time.sleep(1.0)
            st = m.js("""
                const errEl = document.getElementById('errorPrinter');
                const bootErr = document.getElementById('rmmz-boot-err');
                const bootMsg = document.getElementById('rmmz-boot-msg');
                const scene = (typeof SceneManager !== 'undefined' && SceneManager._scene)
                    ? SceneManager._scene.constructor.name : null;
                const canvas = document.querySelector('canvas');
                return {
                    url: location.href,
                    swCtrl: !!(navigator.serviceWorker && navigator.serviceWorker.controller),
                    bootMsg: bootMsg ? bootMsg.textContent : null,
                    bootErr: bootErr ? bootErr.textContent : null,
                    errHtml: errEl ? errEl.textContent.slice(0, 300) : null,
                    scene: scene,
                    preloadProg: (typeof PreloadManager !== 'undefined' && PreloadManager.progress) ? PreloadManager.progress() : null,
                    preloadState: (typeof PreloadManager !== 'undefined') ? [PreloadManager._state, PreloadManager._loaded, PreloadManager._total, PreloadManager._loadingRes ? PreloadManager._loadingRes.slice(0,5) : null] : null,
                    poolState: (typeof LoadingPool !== 'undefined') ? [LoadingPool._worker.length, LoadingPool._waiting.length] : null,
                    pixiLoader: (typeof PIXILoaderManager !== 'undefined') ? [PIXILoaderManager.loader.loading, PIXILoaderManager.working.length, Object.keys(PIXILoaderManager.loader.resources), PIXILoaderManager.working.slice(0,3).map(w=>w.resArr)] : null,
                    pixiErrs: (typeof PIXILoaderManager !== 'undefined') ? Object.entries(PIXILoaderManager.loader.resources).filter(([k,v])=>v.error).map(([k,v])=>[k,String(v.error)]) : null,
                    canvas: canvas ? [canvas.width, canvas.height] : null,
                    mainErr: (window.main && window.main.error) ? String(window.main.error) : null,
                    lang: window.$dataLanguage || null,
                };
            """)
            if st != last_state:
                print(f"[t={sec+1:2d}s] {json.dumps(st, ensure_ascii=False)}", flush=True)
                last_state = st
            if st and (st.get("bootErr") or st.get("errHtml") or st.get("mainErr")):
                break
            if st and st.get("scene") == "Scene_Title":
                time.sleep(2.0)
                break

        shot = Path("/Users/bemly/.gemini/antigravity/brain/6a7a83df-6ab8-481a-bb67-26f02abf0de4/scratch/nyaruru_title.png")
        shot.parent.mkdir(parents=True, exist_ok=True)
        m.screenshot(shot)
        print(f"[verify] Saved screenshot: {shot} ({shot.stat().st_size} B)", flush=True)
        m.close()
    finally:
        if zen_proc:
            zen_proc.terminate()
            try:
                zen_proc.wait(timeout=5)
            except Exception:
                zen_proc.kill()
        srv.terminate()
        try:
            srv.wait(timeout=3)
        except Exception:
            srv.kill()
        shutil.rmtree(prof, ignore_errors=True)
        # Print any 404s from server stderr
        srv_log_file.close()
        err_text = Path(srv_log_file.name).read_text(encoding="utf-8", errors="replace")
        os.unlink(srv_log_file.name)
        err_lines = [l for l in err_text.splitlines() if " 404 " in l or " 500 " in l]
        if err_lines:
            print(f"[verify] Server 404/500 lines ({len(err_lines)}):")
            for l in err_lines[:20]:
                print(" ", l)
        else:
            print("[verify] Server 404/500 count: 0")


if __name__ == "__main__":
    main()
