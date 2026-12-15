#!/usr/bin/env python3
"""Decrypt all Nyakori's Rabbit Doll assets from raw/ into staged/, move redundant
M4A audio & duplicate OTF font to unused-assets/, and patch mrd.min.js for zero-decrypt
native browser playback (AVIF/AVFP/AVFD + Ogg Opus)."""
from __future__ import annotations

import hashlib
import json
import shutil
import time
from collections import Counter
from pathlib import Path

import numpy as np

ROOT = Path("/Users/bemly/Projects/webgame/RMMV/nyakori")
RAW = ROOT / "raw"
STAGED = ROOT / "staged"
UNUSED = ROOT / "unused-assets"
CACHE = ROOT / "compress_cache"

RPGMV_HDR = bytes.fromhex("5250474d560000000003010000000000")


def pe_gxxx(name: str, data: bytes) -> bytes:
    key = hashlib.md5((name + "emhr7a5c").encode("ascii")).digest()
    arr = np.frombuffer(data, dtype=np.uint8)
    k = np.frombuffer(key, dtype=np.uint8)
    idx = np.arange(len(arr)) & 15
    return (arr ^ k[idx]).tobytes()


def patch_mrd_js(js: str) -> str:
    # 1. Remove referrer check so game loads from any Hub/link/iframe
    old_ref = 'if(""!=a.referrer)throw console.log("Can not be displayed here!"),"Authorization failed!";'
    assert old_ref in js, "referrer check not found"
    js = js.replace(old_ref, "", 1)

    # 2. Disable pe.gxxx XOR at runtime (all staged files are already decrypted!)
    old_pe = 'pe.gxxx=function(d,a){d=md5.compute(d.substr(d.lastIndexOf("/")+1)+"emhr7a5c");var c=Math.ceil(d.length/2),b=new Uint8Array(c);for(i=0;i<c;i++)b[i]=parseInt("0x"+d.substr(2*i,2),16);pe.gxxxx(b,c,a)}'
    assert old_pe in js, "pe.gxxx definition not found"
    js = js.replace(old_pe, "pe.gxxx=function(){}", 1)

    # 3. Direct native <img> loading for Decrypter.decryptImg (zero XHR/Blob overhead, native AVIF/AVFP/AVFD!)
    old_dimg = 'Decrypter.decryptImg=function(d,a){d=this.extToEncryptExt(d);var c=new XMLHttpRequest;c.open("GET",d);c.responseType="arraybuffer";c.send();c.onload=function(){if(this.status<Decrypter._xhrOk){var b=Decrypter.decryptArrayBufferImg(d,c.response);a._image.src=Decrypter.createBlobUrl(b);a._image.addEventListener("load",a._loadListener=Bitmap.prototype._onLoad.bind(a));a._image.addEventListener("error",a._errorListener=a._loader||Bitmap.prototype._onError.bind(a))}};c.onerror=function(){a._loader?a._loader():a._onError()}};'
    new_dimg = 'Decrypter.decryptImg=function(d,a){d=this.extToEncryptExt(d);a._image.src=d;a._image.addEventListener("load",a._loadListener=Bitmap.prototype._onLoad.bind(a));a._image.addEventListener("error",a._errorListener=a._loader||Bitmap.prototype._onError.bind(a))};'
    assert old_dimg in js, "Decrypter.decryptImg not found"
    js = js.replace(old_dimg, new_dimg, 1)

    # 4. No-op Decrypter.decryptArrayBuffer & decryptArrayBufferImg (audio/img already decrypted)
    old_dab_img = 'Decrypter.decryptArrayBufferImg=function(d,a){pe.gxxx(d,a);return Decrypter.decryptArrayBuffer.call(this,a)};'
    assert old_dab_img in js, "Decrypter.decryptArrayBufferImg not found"
    js = js.replace(old_dab_img, "Decrypter.decryptArrayBufferImg=function(d,a){return a};", 1)

    old_dab = 'Decrypter.decryptArrayBuffer=function(d){if(!d)return null;var a=new Uint8Array(d,0,this._headerlength),c,b=this.SIGNATURE+this.VER+this.REMAIN,e=new Uint8Array(16);for(c=0;c<this._headerlength;c++)e[c]=parseInt("0x"+b.substr(2*c,2),16);for(c=0;c<this._headerlength;c++)if(a[c]!==e[c])throw Error("Header is wrong");d=this.cutArrayHeader(d,Decrypter._headerlength);a=new DataView(d);this.readEncryptionkey();if(d)for(b=new Uint8Array(d),c=0;c<this._headerlength;c++)b[c]^=parseInt(Decrypter._encryptionKey[c],16),a.setUint8(c,b[c]);return d};'
    assert old_dab in js, "Decrypter.decryptArrayBuffer not found"
    js = js.replace(old_dab, "Decrypter.decryptArrayBuffer=function(d){return d};", 1)

    # 5. Support Ogg Opus (OpusHead / OpusTags) in WebAudio.prototype._readOgg for seamless looping
    old_ogg = '"vorb"===this._readFourCharacters(d,a+1)&&(c=d[a],1===c?this._sampleRate=this._readLittleEndian(d,a+12):3===c&&this._readMetaData(d,a,e[k]),c=!0)'
    new_ogg = '"vorb"===this._readFourCharacters(d,a+1)?(c=d[a],1===c?this._sampleRate=this._readLittleEndian(d,a+12):3===c&&this._readMetaData(d,a,e[k]),c=!0):"Opus"===this._readFourCharacters(d,a)&&("Head"===this._readFourCharacters(d,a+4)?this._sampleRate=48E3:"Tags"===this._readFourCharacters(d,a+4)&&this._readMetaData(d,a,e[k]),c=!0)'
    assert old_ogg in js, "WebAudio._readOgg vorb pattern not found"
    js = js.replace(old_ogg, new_ogg, 1)

    # 6. Skip Android Kuaibao (好游快爆) privacy policy popup in Web mode
    old_kb = 'Scene_Boot.prototype.kuaibaoStartUp=function(){this.isFirstRun()&&'
    assert old_kb in js, "kuaibaoStartUp not found"
    js = js.replace(old_kb, 'Scene_Boot.prototype.kuaibaoStartUp=function(){return;this.isFirstRun()&&', 1)

    # 7. Auto-resume AudioContext on first user gesture (prevent silent browser autoplay block)
    gesture_hook = (
        '\n;(function(){function _r(){if(window.WebAudio&&WebAudio._context&&WebAudio._context.state==="suspended")'
        '{WebAudio._context.resume().catch(function(){});}}'
        '["pointerdown","touchstart","mousedown","keydown","click"].forEach(function(ev){'
        'window.addEventListener(ev,_r,{capture:true,passive:true});});})();\n'
    )
    js += gesture_hook
    return js


def main() -> None:
    t0 = time.time()
    if STAGED.exists():
        shutil.rmtree(STAGED)
    STAGED.mkdir(parents=True, exist_ok=True)
    UNUSED.mkdir(parents=True, exist_ok=True)
    CACHE.mkdir(parents=True, exist_ok=True)

    # 1. Read encryptionKey from System.json
    img_raw = RAW / "img"
    sys_h = hashlib.md5(b"System.json").hexdigest()
    sys_json = json.loads(pe_gxxx(sys_h, (img_raw / sys_h).read_bytes()).decode("utf-8"))
    enc_key = bytes.fromhex(sys_json["encryptionKey"])
    print(f"[stage] Title={sys_json.get('gameTitle')!r}, key={sys_json['encryptionKey']}", flush=True)

    # 2. Decrypt all hashed files in raw/img/*
    img_dst = STAGED / "img"
    img_dst.mkdir(parents=True, exist_ok=True)
    m4a_unused_dir = UNUSED / "m4a_duplicates"
    m4a_unused_dir.mkdir(parents=True, exist_ok=True)

    file_types: dict[str, str] = {}
    counts: Counter[str] = Counter()
    sizes: Counter[str] = Counter()

    for p in sorted(img_raw.iterdir()):
        if not p.is_file():
            continue
        b = pe_gxxx(p.name, p.read_bytes())
        if b[:16] == RPGMV_HDR:
            body = bytearray(b[16:])
            for i in range(min(16, len(body))):
                body[i] ^= enc_key[i]
            b = bytes(body)

        head = b[:8]
        if head.startswith(b"\x89PNG\r\n\x1a\n"):
            kind = "png"
        elif head.startswith(b"OggS"):
            kind = "ogg"
        elif head[4:8] == b"ftyp":
            kind = "m4a"
        elif b[:4] == b"PK\x03\x04":
            kind = "xlsx"
        elif b[:1] in (b"{", b"["):
            kind = "json"
        else:
            kind = "other"

        counts[kind] += 1
        sizes[kind] += len(b)

        if kind == "m4a":
            # Move redundant M4A duplicate to unused-assets/ (Zen/Firefox/Chrome always use OGG)
            (m4a_unused_dir / f"{p.name}.m4a").write_bytes(b)
            continue

        rel = f"img/{p.name}"
        (STAGED / rel).write_bytes(b)
        file_types[rel] = kind

    # 3. Copy img/system/*, icon/*, video/*
    for sub in ("img/system", "icon", "video"):
        src = RAW / sub
        if src.is_dir():
            shutil.copytree(src, STAGED / sub, dirs_exist_ok=True)
            for fp in (STAGED / sub).rglob("*.png"):
                file_types[fp.relative_to(STAGED).as_posix()] = "png"

    # 4. Copy fonts/ (keep TTF only; move duplicate 8 MiB OTF to unused-assets/)
    (STAGED / "fonts").mkdir(parents=True, exist_ok=True)
    shutil.copy2(RAW / "fonts/SourceHanSansCN-Regular.ttf", STAGED / "fonts/SourceHanSansCN-Regular.ttf")
    (UNUSED / "fonts").mkdir(parents=True, exist_ok=True)
    shutil.copy2(RAW / "fonts/SourceHanSansCN-Regular.otf", UNUSED / "fonts/SourceHanSansCN-Regular.otf")
    css = (RAW / "fonts/gamefont.css").read_text("utf-8", errors="replace")
    css = css.replace('url("SourceHanSansCN-Regular.otf"),\r\n\t\t ', "")
    css = css.replace('url("SourceHanSansCN-Regular.otf"),\n\t\t ', "")
    (STAGED / "fonts/gamefont.css").write_text(css, "utf-8")

    # 5. Copy & patch js/mrd.min.js + index.html
    (STAGED / "js").mkdir(parents=True, exist_ok=True)
    mrd_js = (RAW / "js/mrd.min.js").read_text("utf-8", errors="replace")
    mrd_patched = patch_mrd_js(mrd_js)
    (STAGED / "js/mrd.min.js").write_text(mrd_patched, "utf-8")
    shutil.copy2(RAW / "index.html", STAGED / "index.html")

    # Save file type map for compressor & packer
    (CACHE / "staged_types.json").write_text(json.dumps(file_types, indent=1), "utf-8")

    print(f"[stage] Done in {time.time()-t0:.1f}s:")
    for k, sz in sizes.most_common():
        tag = " (moved to unused-assets/)" if k == "m4a" else ""
        print(f"  {k:10s} {counts[k]:5d} files  {sz/1048576:8.2f} MiB{tag}")
    print(f"  duplicate OTF font: 7.98 MiB (moved to unused-assets/)")


if __name__ == "__main__":
    main()
