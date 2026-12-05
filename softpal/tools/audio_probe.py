#!/usr/bin/env python3
"""Audio mixer probe: drive Zen through the title into a dialogue, dump every
trace-audio line with timestamps so the actual group/channel volumes can be
compared against the SOUND menu settings."""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from zenprobe import Marionette, PREFS, ZEN, CLICK_JS  # noqa: E402

def log(msg):
    print(msg, flush=True)

import json  # noqa: E402
import subprocess  # noqa: E402
import tempfile  # noqa: E402

URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8124/?trace"
OUT = sys.argv[2] if len(sys.argv) > 2 else "audio-probe"
SECS = int(sys.argv[3]) if len(sys.argv) > 3 else 40

os.makedirs(OUT, exist_ok=True)
prof = tempfile.mkdtemp(prefix="zen-audio-")
open(os.path.join(prof, "user.js"), "w").write(PREFS)
env = {**os.environ, "MOZ_REMOTE_ALLOW_SYSTEM_ACCESS": "1"}
zen = subprocess.Popen(
    [ZEN, "-profile", prof, "-no-remote", "--marionette", "about:blank"],
    stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT, env=env)
m = None
for _ in range(60):
    time.sleep(1)
    try:
        m = Marionette()
        m.connect()
        break
    except Exception:
        m = None
if not m:
    zen.terminate()
    raise SystemExit("marionette connect failed")

lines = []
try:
    m.send("WebDriver:NewSession", {})
    m.send("WebDriver:Navigate", {"url": URL})
    end = time.time() + SECS
    clicks = 0
    last_pull = 0.0
    while time.time() < end:
        try:
            r = m.send("WebDriver:ExecuteScript", {"script": CLICK_JS, "args": []})
            clicks += 1
            if clicks % 10 == 0:
                log(f"click {clicks}: {r.get('value')}")
        except Exception as e:
            log(f"click err {str(e)[:100]}")
        time.sleep(1.0)
        if time.time() - last_pull >= 3.0:
            last_pull = time.time()
            try:
                got = m.send("WebDriver:ExecuteScript", {
                    "script": "const L=window.__logs||[]; window.__logs=[]; return L;", "args": []})
                for ts, lvl, line in got.get("value", []):
                    if "trace-audio" in line or "trace-save" in line and "portable" in line:
                        lines.append((ts, line))
            except Exception:
                pass
finally:
    m.close()
    zen.terminate()
    try:
        zen.wait(5)
    except Exception:
        zen.kill()

path = os.path.join(OUT, "audio.log")
with open(path, "w") as fh:
    for ts, line in lines:
        fh.write(f"[+{ts}ms] {line}\n")
print(f"audio events: {len(lines)} -> {path}")
for ts, line in lines[:50]:
    print(f"[+{ts}ms] {line[:220]}")
