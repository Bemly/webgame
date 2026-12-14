#!/usr/bin/env python3
"""用 Zen（Firefox 内核）验证 .xip 部署：Marionette 驱动，headless 打开并把结果落盘。

不用 Chrome：本方案的条目级 brotli 解压依赖 `DecompressionStream('brotli')`，
只有 Firefox/Zen 支持，Chrome 会直接报 SyntaxError（浏览器行为差异，不是我们的 bug）。

用法:
    python3 tools/verify_xip.py http://127.0.0.1:8790/bs1/index.html /tmp/xip-verify
    python3 tools/verify_xip.py http://127.0.0.1:8790/bs2/index.html /tmp/xip-verify2 --seconds 120
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pack_xip import GAMES, ROOT  # noqa: E402  同目录的打包器常量

ZEN = "/Applications/Zen.app/Contents/MacOS/zen"
PORT = 2829

PREFS = """\
user_pref("gfx.webrender.all", true);
user_pref("dom.webgpu.enabled", true);
user_pref("gfx.webgpu.force-enabled", true);
user_pref("dom.compression_streams.zstd.enabled", true);
user_pref("media.autoplay.default", 0);
user_pref("media.autoplay.blocking_policy", 0);
user_pref("browser.shell.checkDefaultBrowser", false);
user_pref("browser.sessionstore.resume_from_crash", false);
user_pref("datareporting.policy.dataSubmissionEnabled", false);
user_pref("toolkit.telemetry.enabled", false);
user_pref("marionette.port", %d);
user_pref("dom.webdriver.enabled", false);
user_pref("browser.aboutwelcome.enabled", false);
user_pref("browser.startup.page", 0);
""" % PORT

PROBE_JS = r"""
const c = document.getElementById('canvas') || {};
const s = window.urgeStats || null;
const out = {
  canvas: [c.width || 0, c.height || 0],
  status: (document.getElementById('status') || {}).textContent || '',
  gpu: !!navigator.gpu,
  sw: !!(navigator.serviceWorker && navigator.serviceWorker.controller),
  slug: window.URGE_GAME_SLUG || '',
  title: document.title,
  files: s ? s.fetchedFiles : -1,
  bytes: s ? s.fetchedBytes : -1,
  preloaded: s ? s.preloadedFiles : -1,
  missing: s ? s.missingAssets.slice(0, 5) : [],
  missingCount: s ? s.missingAssets.length : -1,
  idbRestored: s ? s.idbRestored.length : -1,
  err: (document.getElementById('webgpu-error') || {}).style ? document.getElementById('webgpu-error').style.display : '',
};
return JSON.stringify(out);
"""

# 不依赖 WebGPU 的资源链路校验：直接从页面按 URGE 的 URL 形态取条目，
# 由 SW 走 .xip + 条目级 brotli 解压，回来跟磁盘上的原文件比 sha256。
ASSET_CHECK_JS = r"""
return (async () => {
  const paths = arguments[0];
  const hex = (buf) => Array.from(new Uint8Array(buf)).map(b => b.toString(16).padStart(2, '0')).join('');
  const out = [];
  for (const p of paths) {
    try {
      const res = await fetch('assets/' + p.split('/').map(encodeURIComponent).join('/'));
      const buf = await res.arrayBuffer();
      const digest = await crypto.subtle.digest('SHA-256', buf);
      out.push({ path: p, status: res.status, len: buf.byteLength, sha256: hex(digest) });
    } catch (e) {
      out.push({ path: p, error: String(e) });
    }
  }
  return JSON.stringify(out);
})();
"""


class Marionette:
    """Marionette wire protocol 最小实现（与 softpal/tools/drive.py 同源）。"""

    def __init__(self, port: int = PORT, timeout: float = 300.0):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=timeout)
        self.sock.settimeout(timeout)
        self.buf = b""
        self.last_id = 0

    def _recv_exact(self, n: int) -> bytes:
        parts, got = [], 0
        while got < n:
            chunk = self.sock.recv(min(1 << 22, n - got))
            if not chunk:
                raise OSError("no data")
            parts.append(chunk)
            got += len(chunk)
        return b"".join(parts)

    def recv_raw(self) -> bytes:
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

    def send(self, name: str, params: dict):
        self.last_id += 1
        body = json.dumps([0, self.last_id, name, params], separators=(",", ":"))
        self.sock.sendall(f"{len(body.encode())}:{body}".encode())
        msg = json.loads(self.recv_raw())
        if msg[0] != 1:
            raise RuntimeError(f"unexpected message {msg[:2]}")
        if msg[2]:
            raise RuntimeError(f"{name} error: {json.dumps(msg[2])[:800]}")
        return msg[3]


def read_xip_index(xip: Path) -> dict:
    with xip.open("rb") as fh:
        head = fh.read(16)
        if head[:4] != b"QPK1":
            raise SystemExit(f"{xip} 不是 QPK1")
        index_len = int.from_bytes(head[4:8], "little")
        body = fh.read(index_len)
    return json.loads(body.decode("utf-8"))


def pick_check_paths(files: dict) -> list[str]:
    """挑几条有代表性的：brotli 条目 + 未压缩媒体条目。"""
    br = [k for k, v in files.items() if len(v) >= 5 and v[3] == "br"]
    raw = [k for k, v in files.items() if not (len(v) >= 5 and v[3] == "br")]

    def biggest(keys, ext):
        cand = [k for k in keys if k.lower().endswith(ext)]
        return max(cand, key=lambda k: files[k][1]) if cand else None

    picks = [p for p in (biggest(br, ".rvdata2"), biggest(br, ".ttf"), biggest(br, ".wav"),
                         biggest(raw, ".ogg"), biggest(raw, ".avif"), biggest(raw, ".webp")) if p]
    for k in sorted(files)[:2]:
        if k not in picks:
            picks.append(k)
    return picks[:6]


def check_assets(m, url: str, outdir: Path, log, dist: Path, assets_dir: Path) -> int:
    slug = url.rstrip("/").split("/")[-2] if url.rstrip("/").endswith("index.html") else ""
    if not slug:
        parts = [p for p in url.split("/") if p]
        slug = parts[-1] if parts else ""
    files = read_xip_index(dist / GAMES[slug]["xip"])["files"]
    picks = pick_check_paths(files)
    log(f"资源校验条目: {picks}")

    raw = m.send("WebDriver:ExecuteScript", {"script": ASSET_CHECK_JS, "args": [picks]}).get("value")
    results = json.loads(raw or "[]")

    import hashlib
    ok = True
    for item in results:
        path = item.get("path", "")
        local = assets_dir / path
        if item.get("error"):
            log(f"FAIL  {path}: {item['error']}")
            ok = False
            continue
        want_len = local.stat().st_size
        want_sha = hashlib.sha256(local.read_bytes()).hexdigest()
        encoding = files[path][3] if path in files else "?"
        good = (item.get("status") == 200 and item.get("len") == want_len
                and item.get("sha256") == want_sha)
        log(f"{'PASS ' if good else 'FAIL '} {path} [{encoding or 'raw'}] "
            f"status={item.get('status')} len={item.get('len')}/{want_len} "
            f"sha={(item.get('sha256') or '')[:12]}=={want_sha[:12]}")
        ok = ok and good

    (outdir / "asset_check.json").write_text(json.dumps(results, ensure_ascii=False, indent=2),
                                             encoding="utf-8")
    if ok:
        log("资源校验通过：SW 从 .xip 取出的字节与原文件逐字节一致")
        return 0
    log("资源校验失败")
    return 1


def main() -> int:
    if len(sys.argv) < 3:
        print(__doc__)
        return 2
    url = sys.argv[1]
    outdir = Path(sys.argv[2])
    seconds = 90
    if "--seconds" in sys.argv:
        seconds = int(sys.argv[sys.argv.index("--seconds") + 1])
    outdir.mkdir(parents=True, exist_ok=True)

    prof = tempfile.mkdtemp(prefix="zen-xip-")
    Path(prof, "user.js").write_text(PREFS, encoding="utf-8")
    headful = "--headful" in sys.argv
    cmd = [ZEN, "-profile", prof, "-no-remote", "--marionette"]
    if not headful:
        cmd.append("--headless")
    cmd.append("about:blank")
    zen = subprocess.Popen(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.STDOUT,
        env={**os.environ, "MOZ_REMOTE_ALLOW_SYSTEM_ALLOW": "1", "MOZ_REMOTE_ALLOW_SYSTEM_ACCESS": "1"},
    )
    log_lines: list[str] = []

    def log(msg: str) -> None:
        line = f"[{time.strftime('%H:%M:%S')}] {msg}"
        print(line, flush=True)
        log_lines.append(line)

    try:
        m = None
        for _ in range(60):
            time.sleep(1.0)
            if zen.poll() is not None:
                log(f"zen 退出，code={zen.returncode}")
                return 1
            try:
                m = Marionette()
                m.connect()
                break
            except (OSError, ValueError):
                m = None
        if m is None:
            log("marionette 连接超时")
            return 1

        m.send("WebDriver:NewSession", {"capabilities": {"alwaysMatch": {"acceptInsecureCerts": True}}})
        try:
            m.send("WebDriver:SetWindowRect", {"width": 1300, "height": 800, "x": 0, "y": 0})
        except RuntimeError:
            pass

        m.send("WebDriver:ExecuteScript", {
            "script": "return typeof DecompressionStream === 'function' ? 'has-ds' : 'no-ds';",
            "args": [],
        })
        ds = m.send("WebDriver:ExecuteScript", {
            "script": (
                "try { new DecompressionStream('brotli'); return 'brotli-ok'; }"
                " catch (e) { return 'brotli-' + e.name; }"
            ),
            "args": [],
        }).get("value")
        log(f"DecompressionStream: {ds}")

        m.send("WebDriver:Navigate", {"url": url})
        log(f"navigate {url}")

        if "--check-assets" in sys.argv:
            time.sleep(2.5)          # 等 SW 接管
            dist = ROOT / "dist-pak"
            slug_hint = sys.argv[sys.argv.index("--slug") + 1] if "--slug" in sys.argv else "bs1"
            code = check_assets(m, url, outdir, log, dist, ROOT / "games" / GAMES[slug_hint]["assets"])
            (outdir / "verify.log").write_text("\n".join(log_lines) + "\n", encoding="utf-8")
            return code

        last = {}
        ok = False
        for i in range(seconds):
            time.sleep(1.0)
            try:
                raw = m.send("WebDriver:ExecuteScript", {"script": PROBE_JS, "args": []}).get("value")
                last = json.loads(raw or "{}")
            except (RuntimeError, ValueError):
                continue
            if i % 5 == 0:
                log(f"probe {last}")
            if last.get("err") == "flex":
                log("页面报 WebGPU 不可用")
                break
            if last.get("canvas", [0, 0])[0] >= 640 and last.get("files", 0) > 0:
                ok = True
                break

        log(f"final {last}")

        settle = int(sys.argv[sys.argv.index("--settle") + 1]) if "--settle" in sys.argv else 0
        if settle:
            time.sleep(settle)
            try:
                raw = m.send("WebDriver:ExecuteScript", {"script": PROBE_JS, "args": []}).get("value")
                last = json.loads(raw or "{}")
                log(f"settled {last}")
            except (RuntimeError, ValueError):
                pass

        try:
            shot = m.send("WebDriver:TakeScreenshot", {"full": False, "hash": False})
            data = shot.get("value") or (shot if isinstance(shot, str) else "")
            if isinstance(data, dict):
                data = data.get("value", "")
            (outdir / "shot.png").write_bytes(base64.b64decode(data))
            log(f"截图 -> {outdir / 'shot.png'}")
        except Exception as exc:           # noqa: BLE001 - 截图失败不算验证失败
            log(f"截图失败: {exc}")

        (outdir / "verify.log").write_text("\n".join(log_lines) + "\n", encoding="utf-8")
        (outdir / "probe.json").write_text(json.dumps(last, ensure_ascii=False, indent=2), encoding="utf-8")

        if not ok:
            log("验证失败：画面没有起来或者资源拉取为 0")
            return 1
        log("验证通过：画面已起、资源已从 .xip 拉取")
        return 0
    finally:
        try:
            zen.terminate()
            zen.wait(timeout=10)
        except Exception:                  # noqa: BLE001
            zen.kill()


if __name__ == "__main__":
    sys.exit(main())
