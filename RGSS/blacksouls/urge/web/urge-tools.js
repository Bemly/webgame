/* URGE Web Tools: Floating Minimap (inspired by Bemly's minimap.js) + Cheat/Trainer + RGSSGetUTF8 */
(function () {
  const STATE_PATH = "/tmp/urge_state.json";
  const PASSABLE_PATH = "/tmp/urge_passable.json";
  const MAPS_PATH = "/tmp/urge_maps.json";
  const CMD_PATH = "/tmp/urge_cmd.txt";
  const RES_PATH = "/tmp/urge_res.txt";

  function getFS() {
    if (window.Module && window.Module.FS) return window.Module.FS;
    if (typeof FS !== "undefined") return FS;
    if (typeof window.FS !== "undefined") return window.FS;
    return null;
  }

  function readText(path) {
    const fs = getFS();
    if (!fs) return null;
    try {
      return fs.readFile(path, { encoding: "utf8" });
    } catch {
      return null;
    }
  }

  function sendCmd(cmd) {
    const fs = getFS();
    if (!fs) return false;
    try {
      try { fs.unlink(RES_PATH); } catch {}
      fs.writeFile(CMD_PATH, cmd);
      return true;
    } catch (e) {
      console.warn("[urge-tools] sendCmd failed:", e);
      return false;
    }
  }

  // Expose Bemly's RGSSGetUTF8(rubyCode) globally for console or user scripts!
  window.RGSSGetUTF8 = function (rubyCode, timeoutMs = 1500) {
    return new Promise((resolve, reject) => {
      if (!sendCmd("eval:" + rubyCode)) {
        reject(new Error("Emscripten FS not ready"));
        return;
      }
      const start = performance.now();
      const timer = setInterval(() => {
        const res = readText(RES_PATH);
        if (res !== null) {
          clearInterval(timer);
          resolve(res);
        } else if (performance.now() - start > timeoutMs) {
          clearInterval(timer);
          reject(new Error("RGSSGetUTF8 timeout"));
        }
      }, 20);
    });
  };

  // === Inject Styles ===
  const style = document.createElement("style");
  style.textContent = `
    #minimap-box {
      display: none;
      position: fixed;
      top: 10px;
      left: 10px;
      z-index: 35;
      background: rgba(14, 14, 18, 0.86);
      border: 1px solid rgba(255, 255, 255, 0.22);
      border-radius: 8px;
      padding: 6px;
      backdrop-filter: blur(6px);
      box-shadow: 0 8px 24px rgba(0, 0, 0, 0.55);
      user-select: none;
      touch-action: none;
    }
    #minimap-box.open { display: block; }
    #minimap-header {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      font-size: 11px;
      color: #ddd;
      margin-bottom: 4px;
      cursor: move;
    }
    #minimap-title {
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
      max-width: 170px;
    }
    #minimap-header button {
      background: rgba(255,255,255,0.1);
      color: #eee;
      border: none;
      border-radius: 4px;
      padding: 1px 6px;
      font-size: 11px;
      cursor: pointer;
    }
    #minimap-canvas {
      display: block;
      background: #0d0d12;
      border-radius: 4px;
      image-rendering: pixelated;
    }
    #minimap-legend {
      display: flex;
      gap: 8px;
      font-size: 10px;
      color: #aaa;
      margin-top: 4px;
    }
    #minimap-legend span::before {
      content: "● ";
    }
    #cheat-panel {
      display: none;
      position: fixed;
      top: 46px;
      right: 10px;
      width: min(330px, calc(100vw - 20px));
      max-height: calc(100vh - 64px);
      overflow-y: auto;
      background: rgba(18, 18, 22, 0.94);
      border: 1px solid rgba(255, 255, 255, 0.22);
      border-radius: 10px;
      padding: 14px;
      box-sizing: border-box;
      z-index: 42;
      backdrop-filter: blur(10px);
      box-shadow: 0 12px 32px rgba(0, 0, 0, 0.65);
      font-size: 12px;
      color: #eee;
    }
    #cheat-panel.open { display: block; }
    #cheat-panel h3 {
      margin: 0 0 10px 0;
      font-size: 14px;
      display: flex;
      justify-content: space-between;
      align-items: center;
    }
    .cheat-stats {
      background: rgba(255,255,255,0.06);
      border-radius: 6px;
      padding: 7px 9px;
      margin-bottom: 10px;
      font-variant-numeric: tabular-nums;
      line-height: 1.5;
      color: #ccc;
    }
    .cheat-grid {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 6px;
      margin-bottom: 10px;
    }
    .cheat-btn {
      background: rgba(255,255,255,0.1);
      color: #fff;
      border: 1px solid rgba(255,255,255,0.18);
      border-radius: 6px;
      padding: 6px 8px;
      font-size: 12px;
      cursor: pointer;
    }
    .cheat-btn:hover { background: rgba(255,255,255,0.18); }
    .cheat-btn.on {
      background: #c83e3e;
      border-color: rgba(255,190,190,0.65);
    }
    .cheat-row {
      display: flex;
      gap: 6px;
      margin-bottom: 8px;
      align-items: center;
    }
    .cheat-row select, .cheat-row input {
      flex: 1;
      min-width: 0;
      background: rgba(255,255,255,0.08);
      color: #fff;
      border: 1px solid rgba(255,255,255,0.2);
      border-radius: 6px;
      padding: 5px 7px;
      font-size: 12px;
    }
    .cheat-row select option { background: #18181b; color: #eee; }
    #cheat-out {
      font-size: 11px;
      color: #9dd6a5;
      min-height: 16px;
      word-break: break-all;
    }
  `;
  document.head.appendChild(style);

  // === Inject Toolbar Buttons ===
  const toolbar = document.getElementById("toolbar");
  const btnMap = document.createElement("button");
  btnMap.id = "btn-minimap";
  btnMap.type = "button";
  btnMap.textContent = "🗺 小地图";
  btnMap.title = "开关实时小地图 (M)";

  const btnCheat = document.createElement("button");
  btnCheat.id = "btn-cheat";
  btnCheat.type = "button";
  btnCheat.textContent = "⚡ 金手指";
  btnCheat.title = "打开金手指 / 变速 / 传送面板";

  toolbar.insertBefore(btnCheat, toolbar.firstChild);
  toolbar.insertBefore(btnMap, toolbar.firstChild);

  // === Minimap DOM ===
  const mapBox = document.createElement("div");
  mapBox.id = "minimap-box";
  mapBox.innerHTML = `
    <div id="minimap-header">
      <span id="minimap-title">等待进入地图...</span>
      <div>
        <button id="mm-zoom-out" type="button">−</button>
        <button id="mm-zoom-in" type="button">+</button>
        <button id="mm-close" type="button">✕</button>
      </div>
    </div>
    <canvas id="minimap-canvas" width="220" height="180"></canvas>
    <div id="minimap-legend">
      <span style="color:#4af">我</span>
      <span style="color:#f55">敌/BOSS</span>
      <span style="color:#fd4">宝箱</span>
      <span style="color:#6e8">门/传送</span>
      <span style="color:#aaa">事件</span>
    </div>
  `;
  document.body.appendChild(mapBox);

  // === Cheat Panel DOM ===
  const cheatPanel = document.createElement("div");
  cheatPanel.id = "cheat-panel";
  cheatPanel.innerHTML = `
    <h3>
      <span>⚡ 金手指 &amp; 调试</span>
      <button id="btn-close-cheat" type="button" style="background:none;border:none;color:#aaa;cursor:pointer;font-size:16px;">✕</button>
    </h3>
    <div id="cheat-stats" class="cheat-stats">等待游戏进入地图...</div>
    <div class="cheat-grid">
      <button id="ch-heal" class="cheat-btn" type="button">❤ 满血满蓝</button>
      <button id="ch-god" class="cheat-btn" type="button">🛡 无敌锁血: 关</button>
      <button id="ch-through" class="cheat-btn" type="button">👻 穿墙模式: 关</button>
      <button id="ch-noenc" class="cheat-btn" type="button">🕊 关闭遇敌: 关</button>
      <button id="ch-gold" class="cheat-btn" type="button">💰 +100,000 魂</button>
      <button id="ch-lv" class="cheat-btn" type="button">⬆ 等级 +10</button>
    </div>
    <div class="cheat-row">
      <span style="color:#bbb;white-space:nowrap;">游戏变速:</span>
      <button class="cheat-btn ch-speed" data-sp="1" type="button">1x</button>
      <button class="cheat-btn ch-speed" data-sp="2" type="button">2x</button>
      <button class="cheat-btn ch-speed" data-sp="4" type="button">4x</button>
    </div>
    <div class="cheat-row">
      <select id="ch-tp-map"><option value="">-- 选择地图传送 --</option></select>
      <button id="ch-tp-go" class="cheat-btn" type="button">传送</button>
    </div>
    <div class="cheat-row">
      <input id="ch-eval-in" type="text" placeholder="Ruby 表达式 (如 $game_party.gold)">
      <button id="ch-eval-go" class="cheat-btn" type="button">执行</button>
    </div>
    <div id="cheat-out"></div>
  `;
  document.body.appendChild(cheatPanel);

  // === State & Preferences ===
  let minimapOpen = false;
  let cellSize = 6;
  let lastState = null;
  let passableCache = { map_id: -1, w: 0, h: 0, grid: "" };
  let mapsLoaded = false;

  const mmCanvas = document.getElementById("minimap-canvas");
  const mmCtx = mmCanvas.getContext("2d");
  const mmTitle = document.getElementById("minimap-title");
  const cheatStats = document.getElementById("cheat-stats");
  const cheatOut = document.getElementById("cheat-out");

  function setMinimapOpen(open) {
    minimapOpen = open;
    mapBox.classList.toggle("open", open);
    btnMap.classList.toggle("active", open);
  }

  btnMap.addEventListener("click", () => setMinimapOpen(!minimapOpen));
  document.getElementById("mm-close").addEventListener("click", () => setMinimapOpen(false));
  document.getElementById("mm-zoom-in").addEventListener("click", () => { cellSize = Math.min(14, cellSize + 2); drawMinimap(); });
  document.getElementById("mm-zoom-out").addEventListener("click", () => { cellSize = Math.max(3, cellSize - 2); drawMinimap(); });

  btnCheat.addEventListener("click", () => {
    const open = !cheatPanel.classList.contains("open");
    cheatPanel.classList.toggle("open", open);
    btnCheat.classList.toggle("active", open);
    const sp = document.getElementById("settings-panel");
    if (open && sp) sp.classList.remove("open");
  });
  document.getElementById("btn-close-cheat").addEventListener("click", () => {
    cheatPanel.classList.remove("open");
    btnCheat.classList.remove("active");
  });

  // Drag minimap
  const mmHeader = document.getElementById("minimap-header");
  let drag = null;
  mmHeader.addEventListener("pointerdown", (e) => {
    if (e.target.tagName === "BUTTON") return;
    const r = mapBox.getBoundingClientRect();
    drag = { id: e.pointerId, dx: e.clientX - r.left, dy: e.clientY - r.top };
    mmHeader.setPointerCapture(e.pointerId);
  });
  mmHeader.addEventListener("pointermove", (e) => {
    if (!drag || e.pointerId !== drag.id) return;
    mapBox.style.left = Math.max(4, Math.min(window.innerWidth - 100, e.clientX - drag.dx)) + "px";
    mapBox.style.top = Math.max(4, Math.min(window.innerHeight - 60, e.clientY - drag.dy)) + "px";
  });
  mmHeader.addEventListener("pointerup", () => { drag = null; });

  // Cheat button handlers
  document.getElementById("ch-heal").addEventListener("click", () => { sendCmd("heal"); cheatOut.textContent = "已回满血蓝"; });
  document.getElementById("ch-god").addEventListener("click", () => {
    const next = !(lastState && lastState.god);
    sendCmd("god:" + (next ? "1" : "0"));
  });
  document.getElementById("ch-through").addEventListener("click", () => {
    const next = !(lastState && lastState.through);
    sendCmd("through:" + (next ? "1" : "0"));
  });
  document.getElementById("ch-noenc").addEventListener("click", () => {
    const next = !(lastState && lastState.no_enc);
    sendCmd("no_enc:" + (next ? "1" : "0"));
  });
  document.getElementById("ch-gold").addEventListener("click", () => { sendCmd("gold:100000"); cheatOut.textContent = "+100,000 魂"; });
  document.getElementById("ch-lv").addEventListener("click", () => { sendCmd("lv:10"); cheatOut.textContent = "主角等级 +10"; });
  document.querySelectorAll(".ch-speed").forEach((b) => {
    b.addEventListener("click", () => {
      const sp = b.getAttribute("data-sp");
      sendCmd("speed:" + sp);
      cheatOut.textContent = "游戏变速已设为 " + sp + "x";
    });
  });
  document.getElementById("ch-tp-go").addEventListener("click", () => {
    const mid = document.getElementById("ch-tp-map").value;
    if (!mid) return;
    sendCmd(`tp:${mid},5,5`);
    cheatOut.textContent = "已请求传送至地图 #" + mid;
  });
  document.getElementById("ch-eval-go").addEventListener("click", async () => {
    const code = document.getElementById("ch-eval-in").value.trim();
    if (!code) return;
    try {
      const res = await window.RGSSGetUTF8(code);
      cheatOut.textContent = "=> " + res;
    } catch (e) {
      cheatOut.textContent = "错误: " + e.message;
    }
  });

  function drawMinimap() {
    if (!minimapOpen || !lastState || !lastState.w) return;
    const { map_id, map_name, w, h, px, py, events } = lastState;
    mmTitle.textContent = `#${map_id} ${map_name} (${px},${py})`;

    const viewW = Math.min(280, Math.max(180, w * cellSize));
    const viewH = Math.min(220, Math.max(140, h * cellSize));
    if (mmCanvas.width !== viewW || mmCanvas.height !== viewH) {
      mmCanvas.width = viewW;
      mmCanvas.height = viewH;
    }

    mmCtx.fillStyle = "#0b0b10";
    mmCtx.fillRect(0, 0, viewW, viewH);

    // Center camera around player if map is larger than canvas
    const mapPxW = w * cellSize;
    const mapPxH = h * cellSize;
    let ox = Math.floor((viewW - mapPxW) / 2);
    let oy = Math.floor((viewH - mapPxH) / 2);
    if (mapPxW > viewW) {
      ox = Math.round(viewW / 2 - (px + 0.5) * cellSize);
      ox = Math.min(0, Math.max(viewW - mapPxW, ox));
    }
    if (mapPxH > viewH) {
      oy = Math.round(viewH / 2 - (py + 0.5) * cellSize);
      oy = Math.min(0, Math.max(viewH - mapPxH, oy));
    }

    // Draw passable tiles
    if (passableCache.map_id === map_id && passableCache.grid.length === w * h) {
      const g = passableCache.grid;
      for (let y = 0; y < h; y++) {
        const sy = oy + y * cellSize;
        if (sy + cellSize < 0 || sy > viewH) continue;
        for (let x = 0; x < w; x++) {
          const sx = ox + x * cellSize;
          if (sx + cellSize < 0 || sx > viewW) continue;
          const pass = g.charCodeAt(y * w + x) === 49; // '1'
          mmCtx.fillStyle = pass ? "#3b4252" : "#1a1c24";
          mmCtx.fillRect(sx, sy, cellSize - (cellSize >= 5 ? 1 : 0), cellSize - (cellSize >= 5 ? 1 : 0));
        }
      }
    }

    // Draw events by type
    const colors = ["#b8beca", "#ff4d5a", "#ffd43b", "#51cf66"];
    if (Array.isArray(events)) {
      for (const ev of events) {
        const [, ex, ey, etype] = ev;
        const sx = ox + ex * cellSize;
        const sy = oy + ey * cellSize;
        mmCtx.fillStyle = colors[etype] || colors[0];
        const pad = Math.max(0, Math.floor(cellSize * 0.15));
        mmCtx.fillRect(sx + pad, sy + pad, Math.max(2, cellSize - pad * 2), Math.max(2, cellSize - pad * 2));
      }
    }

    // Draw player
    const psx = ox + px * cellSize;
    const psy = oy + py * cellSize;
    mmCtx.fillStyle = "#33b5ff";
    mmCtx.fillRect(psx, psy, cellSize, cellSize);
    mmCtx.strokeStyle = "#ffffff";
    mmCtx.lineWidth = 1;
    mmCtx.strokeRect(psx + 0.5, psy + 0.5, Math.max(1, cellSize - 1), Math.max(1, cellSize - 1));
  }

  function updateUI() {
    if (!lastState) return;
    const s = lastState;
    if (s.map_id) {
      cheatStats.textContent =
        `地图 #${s.map_id} ${s.map_name} (${s.px}, ${s.py})\n` +
        `LV ${s.lv} | HP ${s.hp}/${s.mhp} | MP ${s.mp}/${s.mmp} | 魂 ${s.gold}`;
    }
    const bGod = document.getElementById("ch-god");
    bGod.classList.toggle("on", !!s.god);
    bGod.textContent = "🛡 无敌锁血: " + (s.god ? "开" : "关");

    const bThr = document.getElementById("ch-through");
    bThr.classList.toggle("on", !!s.through);
    bThr.textContent = "👻 穿墙模式: " + (s.through ? "开" : "关");

    const bNoE = document.getElementById("ch-noenc");
    bNoE.classList.toggle("on", !!s.no_enc);
    bNoE.textContent = "🕊 关闭遇敌: " + (s.no_enc ? "开" : "关");

    document.querySelectorAll(".ch-speed").forEach((b) => {
      b.classList.toggle("on", Number(b.getAttribute("data-sp")) === (s.speed || 1));
    });
  }

  // Poll /tmp/urge_state.json at ~8 Hz (cheap RAM-only MEMFS read)
  setInterval(() => {
    if (!minimapOpen && !cheatPanel.classList.contains("open")) return;
    const raw = readText(STATE_PATH);
    if (!raw) return;
    try {
      lastState = JSON.parse(raw);
    } catch {
      return;
    }
    if (lastState.map_id && lastState.map_id !== passableCache.map_id) {
      const pr = readText(PASSABLE_PATH);
      if (pr) {
        try { passableCache = JSON.parse(pr); } catch {}
      }
    }
    if (!mapsLoaded) {
      const mr = readText(MAPS_PATH);
      if (mr) {
        try {
          const list = JSON.parse(mr);
          const sel = document.getElementById("ch-tp-map");
          for (const [id, name] of list) {
            const opt = document.createElement("option");
            opt.value = String(id);
            opt.textContent = `#${id} ${name}`;
            sel.appendChild(opt);
          }
          mapsLoaded = true;
        } catch {}
      }
    }
    updateUI();
    drawMinimap();
  }, 125);
})();
