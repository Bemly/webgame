/* RMMZ Web Tools: Floating Minimap + Cheat/Trainer + Resolution Switcher + Mobile Pad + Save Export/Import
 * Modeled after RGSS/blacksouls urge-tools.js & engine/index.html for RPG Maker MZ.
 */
(function () {
  "use strict";

  const PREF_KEY = "rmmz_almiocion_prefs_v1";
  const NATIVE_W = 816;
  const NATIVE_H = 624;

  const isCoarsePointer = () =>
    (window.matchMedia && window.matchMedia("(pointer: coarse)").matches) ||
    ("ontouchstart" in window && window.innerWidth <= 960);

  function loadPrefs() {
    const defaults = {
      preset: "fit",
      customW: 1280,
      customH: 720,
      nativeResize: false,
      keepAspect: true,
      pixelated: false,
      mobileMode: isCoarsePointer(),
      rotation: 0,
    };
    try {
      return Object.assign(defaults, JSON.parse(localStorage.getItem(PREF_KEY) || "{}"));
    } catch {
      return defaults;
    }
  }
  const prefs = loadPrefs();
  function savePrefs() {
    try { localStorage.setItem(PREF_KEY, JSON.stringify(prefs)); } catch {}
  }
  function getGameCanvas() {
    return document.getElementById("GameCanvas") || document.getElementById("gameCanvas");
  }

  // === Cheat State ===
  const cheat = {
    god: false,
    through: false,
    noEnc: false,
    oneHit: false,
    speed: 1,
  };
  let hooksInstalled = false;

  function installGameHooks() {
    if (hooksInstalled) return;
    if (typeof Game_Player === "undefined" || typeof Game_Battler === "undefined" || typeof SceneManager === "undefined") {
      return;
    }
    hooksInstalled = true;

    // 1. God mode: prevent HP drop for party actors
    const _gainHp = Game_Battler.prototype.gainHp;
    Game_Battler.prototype.gainHp = function (value) {
      if (cheat.god && this.isActor && this.isActor() && value < 0) {
        value = 0;
      }
      _gainHp.call(this, value);
      if (cheat.god && this.isActor && this.isActor() && this.hp <= 0) {
        this.setHp(this.mhp);
      }
    };
    const _setHp = Game_BattlerBase.prototype.setHp;
    Game_BattlerBase.prototype.setHp = function (hp) {
      if (cheat.god && this.isActor && this.isActor() && hp < this.hp) {
        hp = Math.max(hp, this.mhp);
      }
      _setHp.call(this, hp);
    };

    // 2. One-hit kill for actor attacks
    const _executeDamage = Game_Action.prototype.executeDamage;
    Game_Action.prototype.executeDamage = function (target, value) {
      if (cheat.oneHit && this.subject() && this.subject().isActor && this.subject().isActor() && target.isEnemy && target.isEnemy() && value > 0) {
        value = Math.max(value, target.hp + 99999);
      }
      _executeDamage.call(this, target, value);
    };

    // 3. No random encounters
    const _executeEncounter = Game_Player.prototype.executeEncounter;
    Game_Player.prototype.executeEncounter = function () {
      if (cheat.noEnc) return false;
      return _executeEncounter.call(this);
    };

    // 4. Keep through mode across transfers
    const _performTransfer = Game_Player.prototype.performTransfer;
    Game_Player.prototype.performTransfer = function () {
      _performTransfer.call(this);
      if (cheat.through) this.setThrough(true);
    };

    // 5. Game speed multiplier (fractional accumulator for 1.5x, 2x, 3x, 4x)
    let speedAccum = 0;
    const _updateMain = SceneManager.updateMain;
    SceneManager.updateMain = function () {
      if (cheat.speed <= 1) {
        _updateMain.call(this);
        return;
      }
      speedAccum += cheat.speed;
      const steps = Math.min(6, Math.floor(speedAccum));
      speedAccum -= steps;
      for (let i = 0; i < steps; i++) {
        _updateMain.call(this);
      }
    };
  }

  // === Inject Styles ===
  const style = document.createElement("style");
  style.textContent = `
    :root {
      --rm-panel: rgba(18, 18, 22, 0.93);
      --rm-border: rgba(255, 255, 255, 0.22);
      --rm-accent: #c83e3e;
    }
    #gameCanvas.pixelated, #GameCanvas.pixelated {
      image-rendering: pixelated !important;
      image-rendering: crisp-edges !important;
    }
    #rmmz-toolbar {
      position: fixed;
      top: 10px;
      right: 10px;
      display: flex;
      flex-wrap: wrap;
      justify-content: flex-end;
      gap: 6px;
      z-index: 9990;
      opacity: 0.55;
      transition: opacity 0.2s;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", sans-serif;
    }
    #rmmz-toolbar:hover, #rmmz-toolbar.pinned { opacity: 1; }
    #rmmz-toolbar button {
      background: rgba(24, 24, 28, 0.88);
      color: #eee;
      border: 1px solid var(--rm-border);
      border-radius: 6px;
      padding: 5px 10px;
      font-size: 12px;
      cursor: pointer;
      backdrop-filter: blur(6px);
    }
    #rmmz-toolbar button:hover { background: rgba(60, 60, 68, 0.94); }
    #rmmz-toolbar button.active {
      background: var(--rm-accent);
      border-color: rgba(255, 190, 190, 0.6);
      color: #fff;
    }

    /* Minimap */
    #rmmz-minimap {
      display: none;
      position: fixed;
      top: 10px;
      left: 10px;
      z-index: 9992;
      background: rgba(14, 14, 18, 0.88);
      border: 1px solid var(--rm-border);
      border-radius: 8px;
      padding: 6px;
      backdrop-filter: blur(6px);
      box-shadow: 0 8px 24px rgba(0, 0, 0, 0.55);
      user-select: none;
      touch-action: none;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", sans-serif;
    }
    #rmmz-minimap.open { display: block; }
    #rmmz-mm-header {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      font-size: 11px;
      color: #ddd;
      margin-bottom: 4px;
      cursor: move;
    }
    #rmmz-mm-title {
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
      max-width: 175px;
    }
    #rmmz-mm-header button {
      background: rgba(255,255,255,0.1);
      color: #eee;
      border: none;
      border-radius: 4px;
      padding: 1px 6px;
      font-size: 11px;
      cursor: pointer;
    }
    #rmmz-mm-canvas {
      display: block;
      background: #0d0d12;
      border-radius: 4px;
      image-rendering: pixelated;
    }
    #rmmz-mm-legend {
      display: flex;
      gap: 8px;
      font-size: 10px;
      color: #aaa;
      margin-top: 4px;
    }
    #rmmz-mm-legend span::before { content: "● "; }

    /* Popover Panels */
    .rmmz-panel {
      display: none;
      position: fixed;
      top: 46px;
      right: 10px;
      width: min(340px, calc(100vw - 20px));
      max-height: calc(100vh - 64px);
      overflow-y: auto;
      background: var(--rm-panel);
      border: 1px solid var(--rm-border);
      border-radius: 10px;
      padding: 14px;
      box-sizing: border-box;
      z-index: 9995;
      backdrop-filter: blur(10px);
      box-shadow: 0 12px 32px rgba(0, 0, 0, 0.65);
      font-size: 12px;
      color: #eee;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", sans-serif;
    }
    .rmmz-panel.open { display: block; }
    .rmmz-panel h3 {
      margin: 0 0 10px 0;
      font-size: 14px;
      display: flex;
      justify-content: space-between;
      align-items: center;
    }
    .rmmz-panel h3 button {
      background: none; border: none; color: #aaa; cursor: pointer; font-size: 16px;
    }
    .rmmz-stats {
      background: rgba(255,255,255,0.06);
      border-radius: 6px;
      padding: 7px 9px;
      margin-bottom: 10px;
      font-variant-numeric: tabular-nums;
      line-height: 1.5;
      color: #ccc;
      white-space: pre-line;
    }
    .rmmz-grid {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 6px;
      margin-bottom: 10px;
    }
    .rmmz-btn {
      background: rgba(255,255,255,0.1);
      color: #fff;
      border: 1px solid rgba(255,255,255,0.18);
      border-radius: 6px;
      padding: 6px 8px;
      font-size: 12px;
      cursor: pointer;
    }
    .rmmz-btn:hover { background: rgba(255,255,255,0.18); }
    .rmmz-btn.on { background: var(--rm-accent); border-color: rgba(255,190,190,0.65); }
    .rmmz-row {
      display: flex;
      gap: 6px;
      margin-bottom: 8px;
      align-items: center;
    }
    .rmmz-row select, .rmmz-row input, .rmmz-setting select, .rmmz-setting input[type="number"] {
      flex: 1;
      min-width: 0;
      background: rgba(255,255,255,0.08);
      color: #fff;
      border: 1px solid rgba(255,255,255,0.2);
      border-radius: 6px;
      padding: 5px 7px;
      font-size: 12px;
      outline: none;
    }
    .rmmz-panel select option { background: #18181b; color: #eee; }
    .rmmz-setting { margin-bottom: 10px; }
    .rmmz-setting label.lbl { display: block; font-size: 12px; color: #bbb; margin-bottom: 4px; }
    .rmmz-custom-grid {
      display: none;
      grid-template-columns: 1fr auto 1fr;
      gap: 6px;
      align-items: center;
      margin-top: 6px;
    }
    .rmmz-custom-grid.show { display: grid; }
    .rmmz-chk {
      display: flex;
      align-items: center;
      gap: 8px;
      font-size: 12px;
      color: #ddd;
      margin-top: 7px;
      cursor: pointer;
    }
    #rmmz-res-meta { font-size: 11px; color: #999; margin-top: 6px; }
    #rmmz-cheat-out { font-size: 11px; color: #9dd6a5; min-height: 16px; word-break: break-all; }

    /* Mobile Virtual Gamepad */
    #rmmz-mobile-pad {
      display: none;
      position: fixed;
      inset: 0;
      pointer-events: none;
      z-index: 9985;
      touch-action: none;
      user-select: none;
      -webkit-user-select: none;
    }
    body.rmmz-mobile #rmmz-mobile-pad { display: block; }
    .rmmz-pad-zone { position: fixed; pointer-events: auto; touch-action: none; }
    #rmmz-dpad {
      left: max(16px, env(safe-area-inset-left, 16px));
      bottom: max(20px, env(safe-area-inset-bottom, 20px));
      width: 156px;
      height: 156px;
      border-radius: 50%;
      background: rgba(255,255,255,0.05);
      border: 1px solid rgba(255,255,255,0.14);
    }
    .rmmz-dbtn {
      position: absolute;
      width: 50px;
      height: 50px;
      border-radius: 12px;
      background: rgba(30,30,36,0.68);
      border: 1px solid rgba(255,255,255,0.25);
      color: rgba(255,255,255,0.88);
      font-size: 18px;
      display: flex;
      align-items: center;
      justify-content: center;
      pointer-events: none;
    }
    .rmmz-dbtn.pressed { background: rgba(200,62,62,0.85); transform: scale(0.93); }
    #rmmz-dp-up { left: 53px; top: 4px; }
    #rmmz-dp-down { left: 53px; bottom: 4px; }
    #rmmz-dp-left { left: 4px; top: 53px; }
    #rmmz-dp-right { right: 4px; top: 53px; }
    #rmmz-actions {
      right: max(16px, env(safe-area-inset-right, 16px));
      bottom: max(20px, env(safe-area-inset-bottom, 20px));
      display: flex;
      flex-direction: column;
      align-items: flex-end;
      gap: 10px;
    }
    .rmmz-arow { display: flex; gap: 10px; align-items: center; }
    .rmmz-vbtn {
      min-width: 56px;
      height: 56px;
      border-radius: 50%;
      background: rgba(30,30,36,0.72);
      border: 1.5px solid rgba(255,255,255,0.28);
      color: #fff;
      font-size: 13px;
      font-weight: 600;
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      line-height: 1.1;
      backdrop-filter: blur(4px);
      touch-action: none;
      cursor: pointer;
    }
    .rmmz-vbtn small { font-size: 10px; font-weight: 400; opacity: 0.78; }
    .rmmz-vbtn.primary { width: 68px; height: 68px; background: rgba(185,48,48,0.78); }
    .rmmz-vbtn.pill { min-width: 52px; height: 36px; border-radius: 18px; padding: 0 12px; font-size: 12px; }
    .rmmz-vbtn.pressed, .rmmz-vbtn.toggled { background: rgba(220,72,72,0.92); border-color: #fff; transform: scale(0.94); }
  `;
  document.head.appendChild(style);

  // === Build DOM ===
  const toolbar = document.createElement("div");
  toolbar.id = "rmmz-toolbar";
  toolbar.innerHTML = `
    <button id="rmmz-btn-map" type="button" title="开关实时小地图 (M)">🗺 小地图</button>
    <button id="rmmz-btn-cheat" type="button" title="打开金手指 / 变速 / 传送">⚡ 金手指</button>
    <button id="rmmz-btn-res" type="button" title="分辨率与画面设置">⚙ 分辨率</button>
    <button id="rmmz-btn-mobile" type="button" title="切换手机触屏按键">📱 手机</button>
    <button id="rmmz-btn-rot" type="button" title="旋转屏幕 (0/90/180/270°)">🔄 旋转</button>
    <button id="rmmz-btn-export" type="button" title="导出浏览器存档">导出存档</button>
    <button id="rmmz-btn-import" type="button" title="导入存档 JSON">导入存档</button>
    <button id="rmmz-btn-fs" type="button" title="全屏">全屏</button>
    <input id="rmmz-import-input" type="file" accept=".json" hidden>
  `;
  document.body.appendChild(toolbar);

  const mapBox = document.createElement("div");
  mapBox.id = "rmmz-minimap";
  mapBox.innerHTML = `
    <div id="rmmz-mm-header">
      <span id="rmmz-mm-title">等待进入地图...</span>
      <div>
        <button id="rmmz-mm-out" type="button">−</button>
        <button id="rmmz-mm-in" type="button">+</button>
        <button id="rmmz-mm-close" type="button">✕</button>
      </div>
    </div>
    <canvas id="rmmz-mm-canvas" width="220" height="180"></canvas>
    <div id="rmmz-mm-legend">
      <span style="color:#33b5ff">我</span>
      <span style="color:#ff4d5a">敌/战</span>
      <span style="color:#ffd43b">宝箱</span>
      <span style="color:#51cf66">传送</span>
      <span style="color:#b8beca">事件</span>
    </div>
  `;
  document.body.appendChild(mapBox);

  const cheatPanel = document.createElement("div");
  cheatPanel.id = "rmmz-cheat";
  cheatPanel.className = "rmmz-panel";
  cheatPanel.innerHTML = `
    <h3><span>⚡ 金手指 &amp; 调试</span><button id="rmmz-cheat-close" type="button">✕</button></h3>
    <div id="rmmz-cheat-stats" class="rmmz-stats">等待游戏进入地图...</div>
    <div class="rmmz-grid">
      <button id="rmmz-ch-heal" class="rmmz-btn" type="button">❤ 全队满血满蓝</button>
      <button id="rmmz-ch-god" class="rmmz-btn" type="button">🛡 无敌锁血: 关</button>
      <button id="rmmz-ch-through" class="rmmz-btn" type="button">👻 穿墙模式: 关</button>
      <button id="rmmz-ch-noenc" class="rmmz-btn" type="button">🕊 关闭遇敌: 关</button>
      <button id="rmmz-ch-onehit" class="rmmz-btn" type="button">⚔ 一击必杀: 关</button>
      <button id="rmmz-ch-gold" class="rmmz-btn" type="button">💰 +100,000 金币</button>
      <button id="rmmz-ch-lv" class="rmmz-btn" type="button">⬆ 全队等级 +5</button>
      <button id="rmmz-ch-save" class="rmmz-btn" type="button">💾 随时存档</button>
    </div>
    <div class="rmmz-row">
      <span style="color:#bbb;white-space:nowrap;">游戏变速:</span>
      <button class="rmmz-btn rmmz-sp on" data-sp="1" type="button">1x</button>
      <button class="rmmz-btn rmmz-sp" data-sp="1.5" type="button">1.5x</button>
      <button class="rmmz-btn rmmz-sp" data-sp="2" type="button">2x</button>
      <button class="rmmz-btn rmmz-sp" data-sp="3" type="button">3x</button>
      <button class="rmmz-btn rmmz-sp" data-sp="4" type="button">4x</button>
    </div>
    <div class="rmmz-row">
      <select id="rmmz-tp-map"><option value="">-- 选择传送地图 --</option></select>
    </div>
    <div class="rmmz-row">
      <input id="rmmz-tp-x" type="number" value="10" min="0" placeholder="X" style="max-width:66px">
      <input id="rmmz-tp-y" type="number" value="10" min="0" placeholder="Y" style="max-width:66px">
      <button id="rmmz-tp-go" class="rmmz-btn" type="button" style="flex:1">🚀 传送</button>
    </div>
    <div class="rmmz-row">
      <input id="rmmz-eval-in" type="text" placeholder="JS 表达式 (如 $gameParty.gold())">
      <button id="rmmz-eval-go" class="rmmz-btn" type="button">执行</button>
    </div>
    <div id="rmmz-cheat-out"></div>
  `;
  document.body.appendChild(cheatPanel);

  const resPanel = document.createElement("div");
  resPanel.id = "rmmz-res";
  resPanel.className = "rmmz-panel";
  resPanel.innerHTML = `
    <h3><span>⚙ 显示与分辨率</span><button id="rmmz-res-close" type="button">✕</button></h3>
    <div class="rmmz-setting">
      <label class="lbl" for="rmmz-res-preset">分辨率预设</label>
      <select id="rmmz-res-preset">
        <option value="fit">默认 816×624 (适配窗口)</option>
        <option value="native">原尺寸 816×624 (1:1)</option>
        <option value="720p">720p 宽屏 (1280×720)</option>
        <option value="1080p-43">1080p 4:3 (1440×1080)</option>
        <option value="1080p">1080p 宽屏 (1920×1080)</option>
        <option value="screen">屏幕大小 (铺满当前窗口)</option>
        <option value="custom">自定义分辨率</option>
      </select>
      <div id="rmmz-custom-grid" class="rmmz-custom-grid">
        <input id="rmmz-custom-w" type="number" min="480" max="3840" step="16" value="1280" placeholder="宽">
        <span style="color:#888">×</span>
        <input id="rmmz-custom-h" type="number" min="360" max="2160" step="16" value="720" placeholder="高">
      </div>
      <label class="rmmz-chk">
        <input id="rmmz-chk-native" type="checkbox">
        <span>真实引擎分辨率 (Graphics.resize，扩大视野)</span>
      </label>
      <label class="rmmz-chk">
        <input id="rmmz-chk-aspect" type="checkbox" checked>
        <span>保持画面比例 (防拉伸)</span>
      </label>
      <label class="rmmz-chk">
        <input id="rmmz-chk-pixel" type="checkbox">
        <span>像素锐化 (Pixelated)</span>
      </label>
      <div id="rmmz-res-meta"></div>
    </div>
  `;
  document.body.appendChild(resPanel);

  const mobilePad = document.createElement("div");
  mobilePad.id = "rmmz-mobile-pad";
  mobilePad.innerHTML = `
    <div id="rmmz-dpad" class="rmmz-pad-zone">
      <div id="rmmz-dp-up" class="rmmz-dbtn">▲</div>
      <div id="rmmz-dp-down" class="rmmz-dbtn">▼</div>
      <div id="rmmz-dp-left" class="rmmz-dbtn">◀</div>
      <div id="rmmz-dp-right" class="rmmz-dbtn">▶</div>
    </div>
    <div id="rmmz-actions" class="rmmz-pad-zone">
      <div class="rmmz-arow">
        <button class="rmmz-vbtn pill" data-input="pageup" type="button">Q 上页</button>
        <button class="rmmz-vbtn pill" data-input="pagedown" type="button">W 下页</button>
        <button class="rmmz-vbtn pill" id="rmmz-vbtn-dash" type="button">冲刺</button>
      </div>
      <div class="rmmz-arow">
        <button class="rmmz-vbtn" data-input="escape" type="button">X<small>取消/菜单</small></button>
        <button class="rmmz-vbtn primary" data-input="ok" type="button">Z<small>确认</small></button>
      </div>
    </div>
  `;
  document.body.appendChild(mobilePad);

  // Stop clicks on our UI from leaking to RPG Maker's TouchInput
  for (const el of [toolbar, mapBox, cheatPanel, resPanel, mobilePad]) {
    for (const ev of ["mousedown", "mouseup", "pointerdown", "pointerup", "touchstart", "touchend", "wheel"]) {
      el.addEventListener(ev, (e) => e.stopPropagation());
    }
  }

  // === Panel Toggles ===
  const btnMap = document.getElementById("rmmz-btn-map");
  const btnCheat = document.getElementById("rmmz-btn-cheat");
  const btnRes = document.getElementById("rmmz-btn-res");
  const btnMobile = document.getElementById("rmmz-btn-mobile");
  let minimapOpen = false;
  let cellSize = 6;

  function updateToolbarPin() {
    const anyOpen = cheatPanel.classList.contains("open") || resPanel.classList.contains("open") || prefs.mobileMode;
    toolbar.classList.toggle("pinned", anyOpen);
  }

  function toggleMinimap(force) {
    minimapOpen = typeof force === "boolean" ? force : !minimapOpen;
    mapBox.classList.toggle("open", minimapOpen);
    btnMap.classList.toggle("active", minimapOpen);
  }
  btnMap.addEventListener("click", () => toggleMinimap());
  document.getElementById("rmmz-mm-close").addEventListener("click", () => toggleMinimap(false));
  document.getElementById("rmmz-mm-in").addEventListener("click", () => { cellSize = Math.min(14, cellSize + 1); drawMinimap(); });
  document.getElementById("rmmz-mm-out").addEventListener("click", () => { cellSize = Math.max(3, cellSize - 1); drawMinimap(); });

  btnCheat.addEventListener("click", () => {
    const open = !cheatPanel.classList.contains("open");
    cheatPanel.classList.toggle("open", open);
    btnCheat.classList.toggle("active", open);
    if (open) { resPanel.classList.remove("open"); btnRes.classList.remove("active"); }
    updateToolbarPin();
  });
  document.getElementById("rmmz-cheat-close").addEventListener("click", () => {
    cheatPanel.classList.remove("open");
    btnCheat.classList.remove("active");
    updateToolbarPin();
  });

  btnRes.addEventListener("click", () => {
    const open = !resPanel.classList.contains("open");
    resPanel.classList.toggle("open", open);
    btnRes.classList.toggle("active", open);
    if (open) { cheatPanel.classList.remove("open"); btnCheat.classList.remove("active"); }
    updateToolbarPin();
  });
  document.getElementById("rmmz-res-close").addEventListener("click", () => {
    resPanel.classList.remove("open");
    btnRes.classList.remove("active");
    updateToolbarPin();
  });

  document.getElementById("rmmz-btn-fs").addEventListener("click", () => {
    if (!document.fullscreenElement) {
      document.documentElement.requestFullscreen().catch(() => {});
    } else {
      document.exitFullscreen().catch(() => {});
    }
  });

  window.addEventListener("keydown", (e) => {
    if (e.target && (e.target.tagName === "INPUT" || e.target.tagName === "TEXTAREA" || e.target.tagName === "SELECT")) return;
    if (e.key === "m" || e.key === "M") toggleMinimap();
  });

  // === Draggable Minimap ===
  const mmHeader = document.getElementById("rmmz-mm-header");
  let dragOff = null;
  mmHeader.addEventListener("pointerdown", (e) => {
    if (e.target.tagName === "BUTTON") return;
    const r = mapBox.getBoundingClientRect();
    dragOff = { dx: e.clientX - r.left, dy: e.clientY - r.top };
    mmHeader.setPointerCapture(e.pointerId);
  });
  mmHeader.addEventListener("pointermove", (e) => {
    if (!dragOff) return;
    mapBox.style.left = Math.max(0, Math.min(window.innerWidth - 80, e.clientX - dragOff.dx)) + "px";
    mapBox.style.top = Math.max(0, Math.min(window.innerHeight - 60, e.clientY - dragOff.dy)) + "px";
  });
  mmHeader.addEventListener("pointerup", () => { dragOff = null; });

  // === Minimap Rendering ===
  const mmTitle = document.getElementById("rmmz-mm-title");
  const mmCanvas = document.getElementById("rmmz-mm-canvas");
  const mmCtx = mmCanvas.getContext("2d");
  let passCache = { mapId: -1, w: 0, h: 0, grid: null };
  let lastDrawOrigin = { ox: 0, oy: 0 };

  function isMapReady() {
    return (
      typeof $gameMap !== "undefined" &&
      $gameMap &&
      typeof $dataMap !== "undefined" &&
      $dataMap &&
      $dataMap.data &&
      $dataMap.width > 0 &&
      $dataMap.height > 0 &&
      $gameMap.mapId() > 0 &&
      typeof $gamePlayer !== "undefined" &&
      $gamePlayer
    );
  }

  function buildPassability() {
    if (!isMapReady()) return;
    const mapId = $gameMap.mapId();
    const w = $gameMap.width();
    const h = $gameMap.height();
    const grid = new Uint8Array(w * h);
    for (let y = 0; y < h; y++) {
      for (let x = 0; x < w; x++) {
        const ok =
          $gameMap.isPassable(x, y, 2) ||
          $gameMap.isPassable(x, y, 4) ||
          $gameMap.isPassable(x, y, 6) ||
          $gameMap.isPassable(x, y, 8);
        grid[y * w + x] = ok ? 1 : 0;
      }
    }
    passCache = { mapId, w, h, grid };
  }

  function classifyEvent(ev) {
    if (!ev || ev._erased) return -1;
    const page = ev.page && ev.page();
    if (!page) return -1;
    const list = page.list || [];
    const name = (ev.event() && ev.event().name) || "";
    let hasTransfer = false;
    let hasBattle = false;
    let hasLoot = false;
    for (let i = 0; i < list.length; i++) {
      const code = list[i].code;
      if (code === 201) hasTransfer = true;
      else if (code === 301) hasBattle = true;
      else if (code === 125 || code === 126 || code === 127 || code === 128) hasLoot = true;
    }
    if (hasBattle || /boss|敌|敵|enemy/i.test(name)) return 1;
    if (hasTransfer || /门|門|door|移动|移動|場所/i.test(name)) return 3;
    if (hasLoot || /宝|箱|chest/i.test(name)) return 2;
    if (ev.characterName && !ev.characterName() && !ev.tileId() && list.length <= 1) return -1;
    return 0;
  }

  function drawMinimap() {
    try {
      if (!minimapOpen || !isMapReady()) return;
      const mapId = $gameMap.mapId();
      const w = $gameMap.width();
      const h = $gameMap.height();
      if (!w || !h) return;
      if (passCache.mapId !== mapId || passCache.w !== w || passCache.h !== h) {
        buildPassability();
      }
      if (!passCache.grid || passCache.grid.length !== w * h) return;
      const px = $gamePlayer.x;
      const py = $gamePlayer.y;
      const info = typeof $dataMapInfos !== "undefined" && $dataMapInfos && $dataMapInfos[mapId];
      const mname = (info && info.name) || $gameMap.displayName() || "";
      mmTitle.textContent = `#${mapId} ${mname} (${px},${py})`;

      const viewW = Math.min(280, Math.max(180, w * cellSize));
      const viewH = Math.min(220, Math.max(140, h * cellSize));
      if (mmCanvas.width !== viewW || mmCanvas.height !== viewH) {
        mmCanvas.width = viewW;
        mmCanvas.height = viewH;
      }
      mmCtx.fillStyle = "#0b0b10";
      mmCtx.fillRect(0, 0, viewW, viewH);

      const mapPxW = w * cellSize;
      const mapPxH = h * cellSize;
      let ox = Math.floor((viewW - mapPxW) / 2);
      let oy = Math.floor((viewH - mapPxH) / 2);
      if (mapPxW > viewW) ox = Math.min(0, Math.max(viewW - mapPxW, Math.round(viewW / 2 - (px + 0.5) * cellSize)));
      if (mapPxH > viewH) oy = Math.min(0, Math.max(viewH - mapPxH, Math.round(viewH / 2 - (py + 0.5) * cellSize)));
      lastDrawOrigin = { ox, oy };

      const g = passCache.grid;
      const gap = cellSize >= 5 ? 1 : 0;
      for (let y = 0; y < h; y++) {
        const sy = oy + y * cellSize;
        if (sy + cellSize < 0 || sy > viewH) continue;
        for (let x = 0; x < w; x++) {
          const sx = ox + x * cellSize;
          if (sx + cellSize < 0 || sx > viewW) continue;
          mmCtx.fillStyle = g[y * w + x] ? "#3b4252" : "#1a1c24";
          mmCtx.fillRect(sx, sy, cellSize - gap, cellSize - gap);
        }
      }

      const colors = ["#b8beca", "#ff4d5a", "#ffd43b", "#51cf66"];
      const events = $gameMap.events();
      const pad = Math.max(0, Math.floor(cellSize * 0.15));
      const esz = Math.max(2, cellSize - pad * 2);
      for (let i = 0; i < events.length; i++) {
        const ev = events[i];
        const t = classifyEvent(ev);
        if (t < 0) continue;
        mmCtx.fillStyle = colors[t];
        mmCtx.fillRect(ox + ev.x * cellSize + pad, oy + ev.y * cellSize + pad, esz, esz);
      }

      const psx = ox + px * cellSize;
      const psy = oy + py * cellSize;
      mmCtx.fillStyle = "#33b5ff";
      mmCtx.fillRect(psx, psy, cellSize, cellSize);
      mmCtx.strokeStyle = "#ffffff";
      mmCtx.lineWidth = 1;
      mmCtx.strokeRect(psx + 0.5, psy + 0.5, Math.max(1, cellSize - 1), Math.max(1, cellSize - 1));
    } catch (_) {}
  }

  // Shift+Click on minimap to teleport on current map
  mmCanvas.addEventListener("click", (e) => {
    if (!e.shiftKey || !isMapReady()) return;
    const r = mmCanvas.getBoundingClientRect();
    const tx = Math.floor((e.clientX - r.left - lastDrawOrigin.ox) / cellSize);
    const ty = Math.floor((e.clientY - r.top - lastDrawOrigin.oy) / cellSize);
    if (tx >= 0 && ty >= 0 && tx < $gameMap.width() && ty < $gameMap.height()) {
      $gamePlayer.locate(tx, ty);
      drawMinimap();
    }
  });

  // === Cheat Actions ===
  const cheatOut = document.getElementById("rmmz-cheat-out");
  const cheatStats = document.getElementById("rmmz-cheat-stats");
  const say = (msg) => { cheatOut.textContent = msg; };

  document.getElementById("rmmz-ch-heal").addEventListener("click", () => {
    if (typeof $gameParty === "undefined" || !$gameParty) return;
    $gameParty.members().forEach((a) => a.recoverAll());
    say("全队已满血满蓝并清除异常状态");
  });
  document.getElementById("rmmz-ch-god").addEventListener("click", () => {
    cheat.god = !cheat.god;
    const b = document.getElementById("rmmz-ch-god");
    b.classList.toggle("on", cheat.god);
    b.textContent = "🛡 无敌锁血: " + (cheat.god ? "开" : "关");
  });
  document.getElementById("rmmz-ch-through").addEventListener("click", () => {
    cheat.through = !cheat.through;
    if (typeof $gamePlayer !== "undefined" && $gamePlayer) $gamePlayer.setThrough(cheat.through);
    const b = document.getElementById("rmmz-ch-through");
    b.classList.toggle("on", cheat.through);
    b.textContent = "👻 穿墙模式: " + (cheat.through ? "开" : "关");
  });
  document.getElementById("rmmz-ch-noenc").addEventListener("click", () => {
    cheat.noEnc = !cheat.noEnc;
    const b = document.getElementById("rmmz-ch-noenc");
    b.classList.toggle("on", cheat.noEnc);
    b.textContent = "🕊 关闭遇敌: " + (cheat.noEnc ? "开" : "关");
  });
  document.getElementById("rmmz-ch-onehit").addEventListener("click", () => {
    cheat.oneHit = !cheat.oneHit;
    const b = document.getElementById("rmmz-ch-onehit");
    b.classList.toggle("on", cheat.oneHit);
    b.textContent = "⚔ 一击必杀: " + (cheat.oneHit ? "开" : "关");
  });
  document.getElementById("rmmz-ch-gold").addEventListener("click", () => {
    if (typeof $gameParty === "undefined" || !$gameParty) return;
    $gameParty.gainGold(100000);
    say("金币 +100,000");
  });
  document.getElementById("rmmz-ch-lv").addEventListener("click", () => {
    if (typeof $gameParty === "undefined" || !$gameParty) return;
    $gameParty.members().forEach((a) => a.changeLevel(a.level + 5, false));
    say("全队等级 +5");
  });
  document.getElementById("rmmz-ch-save").addEventListener("click", () => {
    if (typeof SceneManager !== "undefined" && typeof Scene_Save !== "undefined") {
      SceneManager.push(Scene_Save);
    }
  });

  document.querySelectorAll(".rmmz-sp").forEach((b) => {
    b.addEventListener("click", () => {
      cheat.speed = Number(b.getAttribute("data-sp")) || 1;
      document.querySelectorAll(".rmmz-sp").forEach((x) => x.classList.toggle("on", x === b));
      say("当前游戏速度: " + cheat.speed + "x");
    });
  });

  document.getElementById("rmmz-tp-go").addEventListener("click", () => {
    if (typeof $gamePlayer === "undefined" || !$gamePlayer) return;
    const mid = Number(document.getElementById("rmmz-tp-map").value);
    const x = Math.max(0, Number(document.getElementById("rmmz-tp-x").value) || 0);
    const y = Math.max(0, Number(document.getElementById("rmmz-tp-y").value) || 0);
    if (!mid) return say("请先选择目标地图");
    $gamePlayer.reserveTransfer(mid, x, y, 2, 0);
    say(`已传送到地图 #${mid} (${x}, ${y})`);
  });

  document.getElementById("rmmz-eval-go").addEventListener("click", () => {
    const code = document.getElementById("rmmz-eval-in").value.trim();
    if (!code) return;
    try {
      const res = (0, eval)(code);
      say("=> " + String(res));
    } catch (e) {
      say("错误: " + e.message);
    }
  });

  // === Resolution Switcher ===
  const resPresetEl = document.getElementById("rmmz-res-preset");
  const customGrid = document.getElementById("rmmz-custom-grid");
  const customWEl = document.getElementById("rmmz-custom-w");
  const customHEl = document.getElementById("rmmz-custom-h");
  const chkNative = document.getElementById("rmmz-chk-native");
  const chkAspect = document.getElementById("rmmz-chk-aspect");
  const chkPixel = document.getElementById("rmmz-chk-pixel");
  const resMeta = document.getElementById("rmmz-res-meta");

  resPresetEl.value = prefs.preset;
  customWEl.value = String(prefs.customW);
  customHEl.value = String(prefs.customH);
  chkNative.checked = !!prefs.nativeResize;
  chkAspect.checked = !!prefs.keepAspect;
  chkPixel.checked = !!prefs.pixelated;

  function computeTargetDims() {
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    switch (prefs.preset) {
      case "native":   return [NATIVE_W, NATIVE_H];
      case "720p":     return [1280, 720];
      case "1080p-43": return [1440, 1080];
      case "1080p":    return [1920, 1080];
      case "screen":   return [Math.max(480, vw), Math.max(360, vh)];
      case "custom":   return [
        Math.max(480, Math.min(3840, Number(prefs.customW) || 1280)),
        Math.max(360, Math.min(2160, Number(prefs.customH) || 720)),
      ];
      case "fit":
      default:         return [NATIVE_W, NATIVE_H];
    }
  }

  let lastAppliedRes = "";
  const btnRot = document.getElementById("rmmz-btn-rot");
  function updateRotBtn() {
    const r = ((Number(prefs.rotation) || 0) % 360 + 360) % 360;
    btnRot.textContent = r ? `🔄 ${r}°` : "🔄 旋转";
    btnRot.classList.toggle("active", r !== 0);
  }
  updateRotBtn();
  btnRot.addEventListener("click", () => {
    prefs.rotation = (((Number(prefs.rotation) || 0) + 90) % 360);
    savePrefs();
    updateRotBtn();
    applyResolution();
  });

  function applyResolution() {
    const canvas = getGameCanvas();
    if (!canvas || typeof Graphics === "undefined") return;
    const [wantW, wantH] = computeTargetDims();
    const engW = prefs.nativeResize ? wantW : NATIVE_W;
    const engH = prefs.nativeResize ? wantH : NATIVE_H;
    const key = engW + "x" + engH;
    if (key !== lastAppliedRes && typeof Graphics.resize === "function") {
      try {
        Graphics.resize(engW, engH);
        Graphics.boxWidth = engW;
        Graphics.boxHeight = engH;
        lastAppliedRes = key;
      } catch {}
    }

    const rot = ((Number(prefs.rotation) || 0) % 360 + 360) % 360;
    const swapped = (rot === 90 || rot === 270);
    const vw = swapped ? window.innerHeight : window.innerWidth;
    const vh = swapped ? window.innerWidth : window.innerHeight;
    let dispW = wantW;
    let dispH = wantH;
    if (prefs.preset === "fit") {
      const s = Math.min(vw / engW, vh / engH);
      dispW = engW * s;
      dispH = engH * s;
    } else if (prefs.preset === "screen") {
      if (prefs.keepAspect && !prefs.nativeResize) {
        const s = Math.min(vw / engW, vh / engH);
        dispW = engW * s;
        dispH = engH * s;
      } else {
        dispW = vw;
        dispH = vh;
      }
    } else {
      if (dispW > vw || dispH > vh) {
        const s = Math.min(vw / dispW, vh / dispH);
        dispW *= s;
        dispH *= s;
      }
      if (prefs.keepAspect && !prefs.nativeResize) {
        const s = Math.min(dispW / engW, dispH / engH);
        dispW = engW * s;
        dispH = engH * s;
      }
    }
    const w = Math.max(1, Math.round(dispW));
    const h = Math.max(1, Math.round(dispH));
    canvas.style.width = w + "px";
    canvas.style.height = h + "px";
    if (rot !== 0) {
      canvas.style.position = "fixed";
      canvas.style.left = "50%";
      canvas.style.top = "50%";
      canvas.style.right = "auto";
      canvas.style.bottom = "auto";
      canvas.style.margin = "0";
      canvas.style.transformOrigin = "center center";
      canvas.style.transform = `translate(-50%, -50%) rotate(${rot}deg)`;
    } else if (canvas.style.transform) {
      canvas.style.position = "";
      canvas.style.left = "";
      canvas.style.top = "";
      canvas.style.right = "";
      canvas.style.bottom = "";
      canvas.style.margin = "";
      canvas.style.transform = "";
    }
    canvas.classList.toggle("pixelated", !!prefs.pixelated);
    customGrid.classList.toggle("show", prefs.preset === "custom");
    resMeta.textContent = `引擎内部 ${Graphics.width}×${Graphics.height} → 显示 ${w}×${h}${rot ? " 旋转" + rot + "°" : ""} (窗口 ${window.innerWidth}×${window.innerHeight})`;
  }

  for (const el of [resPresetEl, chkNative, chkAspect, chkPixel, customWEl, customHEl]) {
    el.addEventListener("change", () => {
      prefs.preset = resPresetEl.value;
      prefs.nativeResize = chkNative.checked;
      prefs.keepAspect = chkAspect.checked;
      prefs.pixelated = chkPixel.checked;
      prefs.customW = Math.max(480, Math.min(3840, Number(customWEl.value) || 1280));
      prefs.customH = Math.max(360, Math.min(2160, Number(customHEl.value) || 720));
      savePrefs();
      applyResolution();
    });
  }
  window.addEventListener("resize", () => setTimeout(applyResolution, 60));

  // === Mobile Virtual Gamepad ===
  function applyMobileMode() {
    document.body.classList.toggle("rmmz-mobile", !!prefs.mobileMode);
    btnMobile.classList.toggle("active", !!prefs.mobileMode);
    updateToolbarPin();
  }
  applyMobileMode();
  btnMobile.addEventListener("click", () => {
    prefs.mobileMode = !prefs.mobileMode;
    savePrefs();
    applyMobileMode();
  });

  function setGameInput(name, pressed) {
    if (typeof Input === "undefined" || !Input._currentState) return;
    Input._currentState[name] = !!pressed;
  }

  const dpad = document.getElementById("rmmz-dpad");
  const dpEls = {
    up: document.getElementById("rmmz-dp-up"),
    down: document.getElementById("rmmz-dp-down"),
    left: document.getElementById("rmmz-dp-left"),
    right: document.getElementById("rmmz-dp-right"),
  };
  let activeDirs = new Set();
  function updateDpadFromPoint(cx, cy) {
    const r = dpad.getBoundingClientRect();
    const dx = cx - (r.left + r.width / 2);
    const dy = cy - (r.top + r.height / 2);
    const next = new Set();
    if (Math.hypot(dx, dy) > 16) {
      if (Math.abs(dx) > Math.abs(dy) * 0.5) next.add(dx > 0 ? "right" : "left");
      if (Math.abs(dy) > Math.abs(dx) * 0.5) next.add(dy > 0 ? "down" : "up");
    }
    for (const d of ["up", "down", "left", "right"]) {
      const on = next.has(d);
      if (on !== activeDirs.has(d)) setGameInput(d, on);
      dpEls[d].classList.toggle("pressed", on);
    }
    activeDirs = next;
  }
  function clearDpad() {
    for (const d of activeDirs) {
      setGameInput(d, false);
      dpEls[d].classList.remove("pressed");
    }
    activeDirs.clear();
  }
  let dpadPid = null;
  dpad.addEventListener("pointerdown", (e) => {
    dpadPid = e.pointerId;
    dpad.setPointerCapture(e.pointerId);
    updateDpadFromPoint(e.clientX, e.clientY);
  });
  dpad.addEventListener("pointermove", (e) => {
    if (e.pointerId === dpadPid) updateDpadFromPoint(e.clientX, e.clientY);
  });
  dpad.addEventListener("pointerup", (e) => { if (e.pointerId === dpadPid) { dpadPid = null; clearDpad(); } });
  dpad.addEventListener("pointercancel", () => { dpadPid = null; clearDpad(); });

  mobilePad.querySelectorAll("[data-input]").forEach((btn) => {
    const inp = btn.getAttribute("data-input");
    btn.addEventListener("pointerdown", (e) => {
      btn.setPointerCapture(e.pointerId);
      btn.classList.add("pressed");
      setGameInput(inp, true);
    });
    const release = () => { btn.classList.remove("pressed"); setGameInput(inp, false); };
    btn.addEventListener("pointerup", release);
    btn.addEventListener("pointercancel", release);
  });

  let dashToggle = false;
  const dashBtn = document.getElementById("rmmz-vbtn-dash");
  dashBtn.addEventListener("click", () => {
    dashToggle = !dashToggle;
    dashBtn.classList.toggle("toggled", dashToggle);
    setGameInput("shift", dashToggle);
  });

  // === Save Export / Import (localforage for RMMZ, localStorage for RMMV) ===
  document.getElementById("rmmz-btn-export").addEventListener("click", async () => {
    const dump = {};
    if (typeof localforage !== "undefined") {
      const keys = await localforage.keys();
      for (const k of keys) dump[k] = await localforage.getItem(k);
    } else {
      for (let i = 0; i < localStorage.length; i++) {
        const k = localStorage.key(i);
        if (k && k !== PREF_KEY) dump[k] = localStorage.getItem(k);
      }
    }
    const blob = new Blob([JSON.stringify(dump)], { type: "application/json" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "almiocion_saves.json";
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 3000);
  });

  const importInput = document.getElementById("rmmz-import-input");
  document.getElementById("rmmz-btn-import").addEventListener("click", () => importInput.click());
  importInput.addEventListener("change", async () => {
    const file = importInput.files && importInput.files[0];
    if (!file) return;
    try {
      const dump = JSON.parse(await file.text());
      if (typeof localforage !== "undefined") {
        for (const [k, v] of Object.entries(dump)) await localforage.setItem(k, v);
      } else {
        for (const [k, v] of Object.entries(dump)) localStorage.setItem(k, typeof v === "string" ? v : JSON.stringify(v));
      }
      alert("存档导入成功，即将刷新页面。");
      location.reload();
    } catch (e) {
      alert("导入失败: " + e.message);
    }
  });

  // === Main 8Hz UI Sync Loop ===
  let mapsLoaded = false;
  setInterval(() => {
    try {
      installGameHooks();
      const c = getGameCanvas();
      if (c && typeof Graphics !== "undefined") {
        if (prefs.preset !== "fit" || prefs.pixelated || prefs.nativeResize || (Number(prefs.rotation) || 0) !== 0) {
          applyResolution();
        } else {
          resMeta.textContent = `引擎内部 ${Graphics.width}×${Graphics.height} → 显示 ${c.style.width || "auto"}×${c.style.height || "auto"}`;
        }
      }
      if (!mapsLoaded && typeof $dataMapInfos !== "undefined" && Array.isArray($dataMapInfos)) {
        const sel = document.getElementById("rmmz-tp-map");
        for (const info of $dataMapInfos) {
          if (!info || !info.id) continue;
          const opt = document.createElement("option");
          opt.value = String(info.id);
          opt.textContent = `#${info.id} ${info.name}`;
          sel.appendChild(opt);
        }
        mapsLoaded = true;
      }
      if (cheatPanel.classList.contains("open") && isMapReady()) {
        const leader = typeof $gameParty !== "undefined" && $gameParty && $gameParty.leader();
        const info = typeof $dataMapInfos !== "undefined" && $dataMapInfos && $dataMapInfos[$gameMap.mapId()];
        const mname = (info && info.name) || "";
        cheatStats.textContent =
          `地图 #${$gameMap.mapId()} ${mname} (${$gamePlayer.x}, ${$gamePlayer.y})\n` +
          (leader ? `LV ${leader.level} | HP ${leader.hp}/${leader.mhp} | MP ${leader.mp}/${leader.mmp} | 金币 ${$gameParty.gold()}` : "");
      }
      drawMinimap();
    } catch (_) {}
  }, 125);
})();
