<template>
  <div class="hub-root">
    <!-- Unified 3D World: WebGL Hardware + Synchronized CSS3D Live Dual Screens -->
    <div ref="threeContainer" class="webgl-layer"></div>
    <div ref="cssContainer" class="css3d-layer"></div>

    <!-- Real Vue Dual-Screen Components mounted directly onto the 3D New Nintendo 2DS LL! -->
    <div class="css3d-staging-pool">
      <div ref="topScreenRef">
        <ScreenTop
          ref="screenTopComp"
          :games="GAMES"
          :state="state"
          :selected-item="selectedItem"
          :inserted-game-id="state.insertedGameId"
          :active-applet="activeApplet"
          v-model:activity-mode="activityMode"
          v-model:activity-focused-id="activityFocusedId"
          :bgm-on="bgmOn"
          :mic-enabled="micEnabled"
          @close-applet="closeApplet"
          @launch-game="launchGame"
          @set-theme="setTheme"
          @toggle-bgm="toggleBgm"
          @toggle-mic="micEnabled = !micEnabled"
          @replay-boot="replayBoot"
        />
      </div>

      <div ref="bottomScreenRef">
        <ScreenBottom
          :games="GAMES"
          :grid-items="gridItems"
          :selected-index="selectedIndex"
          :selected-item="selectedItem"
          :inserted-game-id="state.insertedGameId"
          :state="state"
          :active-applet="activeApplet"
          v-model:activity-mode="activityMode"
          v-model:activity-focused-id="activityFocusedId"
          :bgm-on="bgmOn"
          :mic-enabled="micEnabled"
          @select-or-launch="selectOrLaunch"
          @launch-selected="launchSelected"
          @launch-game="launchGame"
          @open-manual="openManual"
          @open-desk="switchView('desk')"
          @open-applet="openApplet"
          @close-applet="closeApplet"
          @cycle-theme="cycleTheme"
          @change-zoom="changeZoom"
          @set-theme="setTheme"
          @toggle-bgm="toggleBgm"
          @toggle-mic="micEnabled = !micEnabled"
          @replay-boot="replayBoot"
        />
      </div>
    </div>

    <!-- Top Floating Studio Bar -->
    <header class="hub-topbar">
      <div class="brand-cluster">
        <span class="creeper-chip" title="Minecraft Creeper Edition"></span>
        <div class="brand-text">
          <strong>New Nintendo 2DS LL</strong>
          <span>MINECRAFT EDITION · 3D WEBGAME HUB</span>
        </div>
      </div>

      <nav class="mode-switcher">
        <button :class="{ active: viewMode === 'desk' }" @click="switchView('desk')">
          📦 3D 工作台 · 开盒插卡
        </button>
        <button :class="{ active: viewMode === 'play' }" @click="switchView('play')">
          🎮 3D 展平掌机游玩
        </button>
      </nav>

      <div class="top-tools">
        <button class="pill-btn" :class="{ on: bgmOn }" @click="toggleBgm" title="3DS 原版风格主菜单 BGM">
          {{ bgmOn ? '♫ BGM 开' : '♫ BGM 关' }}
        </button>
        <button class="pill-btn" @click="toggleMute" :title="muted ? '取消静音' : '静音'">
          {{ muted ? '🔇' : '🔊' }}
        </button>
      </div>
    </header>

    <!-- Toast notification -->
    <transition name="toast-pop">
      <div v-if="toastMessage" class="desk-toast">{{ toastMessage }}</div>
    </transition>

    <!-- DESK HUD: Visible while inspecting workbench & inserting cartridges -->
    <transition name="hud-fade">
      <div v-if="viewMode === 'desk'" class="desk-hud-layer">
        <aside class="desk-side-panel">
          <div class="panel-title">主机 & 镜头视角</div>
          <button class="side-btn" @click="setCamera('desk')">🖥 工作台全景</button>
          <button class="side-btn" @click="inspectCreeperLid">🟩 360° 赏苦力怕外壳</button>
          <button class="side-btn" @click="toggleConsoleLid">
            {{ lidOpen ? '📕 合上 2DS 盖子' : '📖 打开 2DS 盖子' }}
          </button>
          <button class="side-btn" @click="setCamera('rack')">🎴 亚克力卡带展示架</button>
          <div class="side-divider"></div>
          <div class="inserted-pill">
            <span>当前已插卡带</span>
            <strong>{{ insertedGame ? insertedGame.shortTitle : '未插卡' }}</strong>
          </div>
        </aside>

        <section class="desk-bottom-dock">
          <div class="shelf-strip">
            <button
              v-for="g in GAMES"
              :key="g.id"
              class="shelf-card"
              :class="{
                active: activeCaseGame.id === g.id,
                inserted: state.insertedGameId === g.id,
              }"
              @click="pickCaseGame(g)"
            >
              <img :src="g.cover" :alt="g.shortTitle" />
              <div class="sc-meta">
                <b>{{ g.shortTitle }}</b>
                <small>{{ g.genre }}</small>
              </div>
              <span v-if="state.insertedGameId === g.id" class="sc-in-badge">已插卡</span>
            </button>
          </div>

          <div class="ritual-bar">
            <div class="ritual-steps">
              <button class="ritual-btn" :class="{ lit: caseOpen }" @click="toggleCaseOpen">
                <span>1</span> {{ caseOpen ? '合上卡盒' : '打开卡盒' }}
              </button>
              <button
                class="ritual-btn"
                :class="{ lit: cartStageState === 'floating' }"
                @click="extractCartridge"
              >
                <span>2</span> 取出卡带观赏
              </button>
              <button class="ritual-btn accent" @click="insertCartridge">
                <span>3</span> 插入 2DS LL 卡槽
              </button>
              <button v-if="state.insertedGameId" class="ritual-btn subtle" @click="ejectCartridge">
                ⏏ 弹出卡带
              </button>
            </div>

            <button class="enter-handheld-btn" @click="switchView('play')">
              🎮 展平 3D 掌机游玩 →
            </button>
          </div>
        </section>
      </div>
    </transition>

    <!-- PLAY HUD: Minimal subtle corner hints while playing directly on the unfolded 180° 3D console! -->
    <transition name="hud-fade">
      <div v-if="viewMode === 'play'" class="play-hud-hints">
        <button class="play-hint-pill" @click="switchView('desk')">
          ← 放回 3D 工作台换卡带
        </button>
        <span class="play-kbd-tip">可直接点击 3D 实体按键 / 触摸屏，或用方向键 · Enter · Space 吹气</span>
      </div>
    </transition>

    <!-- Digital Game Manual Modal -->
    <ManualModal
      :game="manualGame"
      @close="manualGame = null"
      @inspect-in-3d="inspectGameIn3D"
      @launch="launchGame"
    />

    <!-- Boot Animation -->
    <BootSplash :visible="showBoot" @done="showBoot = false" />

    <!-- Cartridge Drop-In Launch Transition & Playable Game Runner -->
    <GameLaunchOverlay
      :game="runningGame"
      :launch-url="runningUrl"
      @close="onCloseRunningGame"
    />
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted, onUnmounted } from 'vue'
import { GAMES, SYSTEM_APPS, getGameLaunchUrl } from './data/games.js'
import { N2DSLLStage } from './three/N2DSLLStage.js'
import { soundEngine } from './audio/soundEngine.js'
import {
  loadHubState,
  saveHubState,
  recordGameLaunch,
  addPlaySeconds,
} from './utils/activityStore.js'
import ScreenTop from './components/ScreenTop.vue'
import ScreenBottom from './components/ScreenBottom.vue'
import BootSplash from './components/BootSplash.vue'
import GameLaunchOverlay from './components/GameLaunchOverlay.vue'
import ManualModal from './components/ManualModal.vue'

const state = reactive(loadHubState())
const viewMode = ref('desk') // 'desk' | 'play' (unified 3D!)
const showBoot = ref(true)
const bgmOn = ref(false)
const muted = ref(false)
const micEnabled = ref(false)

const threeContainer = ref(null)
const cssContainer = ref(null)
const topScreenRef = ref(null)
const bottomScreenRef = ref(null)
const screenTopComp = ref(null)
let stage = null

// Shared 2DS Home Menu State (live inside the 3D console's CSS3D screens!)
const selectedIndex = ref(0)
const activeApplet = ref(null) // null | 'activity-log' | 'system-settings'
const activityMode = ref('home')
const activityFocusedId = ref('minecraft')

const activeCaseGame = ref(GAMES.find((g) => g.id === state.insertedGameId) || GAMES[0])
const lidOpen = ref(true)
const caseOpen = ref(false)
const cartStageState = ref('in-case')
const toastMessage = ref('')
let toastTimer = null

const manualGame = ref(null)
const runningGame = ref(null)
const runningUrl = ref('')

const insertedGame = computed(() => GAMES.find((g) => g.id === state.insertedGameId) || null)

const gridItems = computed(() => [
  insertedGame.value || {
    id: '__empty_slot__',
    title: '游戏卡带槽（未插卡）',
    subtitle: '点击前往 3D 工作台开盒插入卡带',
  },
  ...GAMES,
  ...SYSTEM_APPS,
])

const selectedItem = computed(() => gridItems.value[selectedIndex.value] || gridItems.value[0])

function showToast(msg) {
  toastMessage.value = msg
  if (toastTimer) clearTimeout(toastTimer)
  toastTimer = setTimeout(() => {
    toastMessage.value = ''
  }, 3000)
}

function switchView(mode) {
  if (viewMode.value === mode) return
  viewMode.value = mode
  if (mode === 'play') {
    lidOpen.value = true
    soundEngine.playLidToggle(true)
    stage?.enterPlayMode()
  } else {
    soundEngine.playBack()
    stage?.exitPlayMode()
  }
}

function setCamera(preset) {
  soundEngine.playCursor()
  if (preset === 'desk' || preset === 'rack') {
    lidOpen.value = true
    stage?.setLidOpen(true)
  }
  stage?.setCameraPreset(preset)
}

function inspectCreeperLid() {
  soundEngine.playLidToggle(false)
  lidOpen.value = false
  caseOpen.value = false
  stage?.setLidOpen(false)
  stage?.setCameraPreset('inspect-lid')
  showToast('已合上主机盖 — 拖动鼠标可 360° 欣赏苦力怕像素浮雕外壳')
}

function toggleConsoleLid() {
  lidOpen.value = !lidOpen.value
  soundEngine.playLidToggle(lidOpen.value)
  stage?.setLidOpen(lidOpen.value)
  if (!lidOpen.value) {
    caseOpen.value = false
    stage?.setCameraPreset('inspect-lid')
  } else {
    stage?.setCameraPreset('desk')
  }
}

function pickCaseGame(game) {
  soundEngine.playCursor()
  activeCaseGame.value = game
  caseOpen.value = true
  cartStageState.value = 'in-case'
  stage?.setCaseGame(game, true)
  stage?.setCameraPreset('case-open')
  showToast(`已拿起《${game.shortTitle}》卡盒 — 点击「取出卡带」或直接「插入卡槽」`)
}

function toggleCaseOpen() {
  caseOpen.value = !caseOpen.value
  if (caseOpen.value) {
    soundEngine.playCaseOpen()
    stage?.openCase(true)
    stage?.setCameraPreset('case-open')
  } else {
    soundEngine.playCaseClose()
    stage?.openCase(false)
    stage?.setCameraPreset('desk')
  }
}

function extractCartridge() {
  caseOpen.value = true
  cartStageState.value = 'floating'
  soundEngine.playCartPop()
  stage?.extractCartridgeFromCase()
  showToast(`已从卡盒取出《${activeCaseGame.value.shortTitle}》卡带 — 再次点击可插入 2DS LL！`)
}

function insertCartridge() {
  lidOpen.value = true
  caseOpen.value = true
  cartStageState.value = 'inserting'
  soundEngine.playCartInsert()
  stage?.insertCartridgeIntoConsole(activeCaseGame.value)
  showToast(`咔嗒！正在将《${activeCaseGame.value.shortTitle}》推入 New 2DS LL 卡槽…`)
}

function ejectCartridge() {
  soundEngine.playCartEject()
  cartStageState.value = 'ejecting'
  state.insertedGameId = null
  saveHubState(state)
  stage?.ejectCartridgeFromConsole()
  showToast('已弹出卡带并收回至卡盒')
}

// --- 2DS Home Menu Logic (drives both CSS3D screens AND 3D hardware buttons!) ---
function moveCursor(dir) {
  if (activeApplet.value) return
  const total = gridItems.value.length
  const rows = state.gridRows || 2
  const cols = Math.ceil(total / rows)
  let next = selectedIndex.value

  if (dir === 'right') next = (selectedIndex.value + 1) % total
  else if (dir === 'left') next = (selectedIndex.value - 1 + total) % total
  else if (dir === 'down') next = Math.min(total - 1, selectedIndex.value + cols)
  else if (dir === 'up') next = Math.max(0, selectedIndex.value - cols)

  if (next !== selectedIndex.value) {
    selectedIndex.value = next
    soundEngine.playCursor()
  } else {
    soundEngine.playWrong()
  }
}

function selectOrLaunch(idx) {
  if (selectedIndex.value === idx) {
    launchSelected()
    return
  }
  selectedIndex.value = idx
  soundEngine.playCursor()
}

function launchSelected() {
  const item = selectedItem.value
  if (!item) return
  if (item.id === '__empty_slot__') {
    soundEngine.playWrong()
    switchView('desk')
    return
  }
  if (item.isSystem) {
    openApplet(item.id)
    return
  }
  launchGame(item)
}

function openManual() {
  const item = selectedItem.value
  soundEngine.playSelect()
  if (!item || item.id === '__empty_slot__' || item.isSystem) {
    switchView('desk')
    return
  }
  manualGame.value = item
}

function openApplet(id) {
  soundEngine.playSelect()
  activeApplet.value = id
  if (id === 'activity-log') activityMode.value = 'home'
}

function closeApplet() {
  activeApplet.value = null
}

function changeZoom(delta) {
  const next = Math.max(1, Math.min(3, (state.gridRows || 2) + delta))
  if (next !== state.gridRows) {
    soundEngine.playZoom(delta < 0)
    state.gridRows = next
    saveHubState(state)
  }
}

function setTheme(themeId) {
  state.theme = themeId
  saveHubState(state)
}

function cycleTheme() {
  const order = ['creeper', 'classic', 'dark']
  const next = order[(order.indexOf(state.theme) + 1) % order.length]
  soundEngine.playSelect()
  setTheme(next)
}

function toggleBgm() {
  bgmOn.value = soundEngine.toggleBgm()
  state.bgmEnabled = bgmOn.value
  saveHubState(state)
}

function toggleMute() {
  muted.value = !muted.value
  soundEngine.setMuted(muted.value)
}

function replayBoot() {
  showBoot.value = true
  soundEngine.playBoot()
}

function inspectGameIn3D(game) {
  manualGame.value = null
  if (viewMode.value !== 'desk') {
    viewMode.value = 'desk'
    stage?.exitPlayMode()
  }
  setTimeout(() => pickCaseGame(game), 140)
}

function launchGame(game) {
  manualGame.value = null
  const url = getGameLaunchUrl(game, state.customUrls)
  if (!url) return
  soundEngine.playLaunch()
  recordGameLaunch(state, game.id)
  runningUrl.value = url
  runningGame.value = game
}

function onCloseRunningGame(playedSeconds) {
  if (runningGame.value && playedSeconds > 0) {
    addPlaySeconds(state, runningGame.value.id, playedSeconds)
  }
  runningGame.value = null
  runningUrl.value = ''
}

function handleHardwareButton(btn) {
  if (btn === 'up' || btn === 'down' || btn === 'left' || btn === 'right') {
    moveCursor(btn)
  } else if (btn === 'a' || btn === 'start') {
    launchSelected()
  } else if (btn === 'b') {
    soundEngine.playBack()
    if (activeApplet.value) activeApplet.value = null
  } else if (btn === 'x') {
    openManual()
  } else if (btn === 'y' || btn === 'l' || btn === 'r') {
    switchView('desk')
  } else if (btn === 'home') {
    soundEngine.playBack()
    if (activeApplet.value) activeApplet.value = null
    else selectedIndex.value = 0
  } else if (btn === 'select') {
    cycleTheme()
  } else if (btn === 'circle') {
    screenTopComp.value?.triggerBlow(1.25)
  }
}

function onKeyDown(e) {
  if (runningGame.value || manualGame.value) return
  if (e.target && ['INPUT', 'TEXTAREA'].includes(e.target.tagName)) return
  if (viewMode.value !== 'play') return

  if (e.key === 'ArrowRight' || e.key === 'd' || e.key === 'D') {
    e.preventDefault()
    stage?.triggerHwButtonVisual('right')
    moveCursor('right')
  } else if (e.key === 'ArrowLeft' || e.key === 'a' || e.key === 'A') {
    e.preventDefault()
    stage?.triggerHwButtonVisual('left')
    moveCursor('left')
  } else if (e.key === 'ArrowDown' || e.key === 's' || e.key === 'S') {
    e.preventDefault()
    stage?.triggerHwButtonVisual('down')
    moveCursor('down')
  } else if (e.key === 'ArrowUp' || e.key === 'w' || e.key === 'W') {
    e.preventDefault()
    stage?.triggerHwButtonVisual('up')
    moveCursor('up')
  } else if (e.key === 'Enter' || e.key === 'z' || e.key === 'Z') {
    if (!activeApplet.value) {
      e.preventDefault()
      stage?.triggerHwButtonVisual('a')
      launchSelected()
    }
  } else if (e.key === 'Escape' || e.key === 'x' || e.key === 'X') {
    e.preventDefault()
    stage?.triggerHwButtonVisual('b')
    if (activeApplet.value) {
      soundEngine.playBack()
      activeApplet.value = null
    } else {
      switchView('desk')
    }
  } else if (e.key === ' ') {
    if (!activeApplet.value) {
      e.preventDefault()
      screenTopComp.value?.triggerBlow(1.3)
    }
  }
}

onMounted(() => {
  soundEngine.preloadAll().then(() => {
    soundEngine.playBoot()
  })

  if (threeContainer.value && cssContainer.value) {
    stage = new N2DSLLStage(threeContainer.value, cssContainer.value, {
      games: GAMES,
      topScreenEl: topScreenRef.value,
      bottomScreenEl: bottomScreenRef.value,
      onSelectCartridge: (gameId, source) => {
        const g = GAMES.find((x) => x.id === gameId)
        if (!g) return
        if (source === 'rack') {
          pickCaseGame(g)
        } else if (source === 'case-cart') {
          if (cartStageState.value === 'floating') {
            insertCartridge()
          } else {
            extractCartridge()
          }
        }
      },
      onClickCase: () => {
        if (viewMode.value === 'desk') toggleCaseOpen()
      },
      onClickConsole: () => {
        if (!lidOpen.value) {
          toggleConsoleLid()
        } else {
          switchView('play')
        }
      },
      onHardwareButton: handleHardwareButton,
      onStageEvent: (event, game) => {
        if (event === 'cartridge-seated' && game) {
          cartStageState.value = 'inserted'
          state.insertedGameId = game.id
          selectedIndex.value = 0
          saveHubState(state)
          showToast(`✨ 《${game.shortTitle}》卡带识别成功！点击掌机或「展平掌机游玩」即可开始`)
        } else if (event === 'cartridge-ejected') {
          cartStageState.value = 'in-case'
        }
      },
    })
  }

  window.addEventListener('keydown', onKeyDown)
})

onUnmounted(() => {
  window.removeEventListener('keydown', onKeyDown)
  stage?.dispose()
  soundEngine.stopBgm()
})
</script>

<style scoped>
.hub-root {
  position: relative;
  width: 100vw;
  height: 100vh;
  overflow: hidden;
  background: #231e19;
}

.webgl-layer {
  position: absolute;
  inset: 0;
  z-index: 1;
}

.css3d-layer {
  position: absolute;
  inset: 0;
  z-index: 2;
  pointer-events: none;
  overflow: hidden;
}

.css3d-staging-pool {
  position: absolute;
  width: 0;
  height: 0;
  overflow: hidden;
  pointer-events: none;
}

/* --- TOP FLOATING BAR --- */
.hub-topbar {
  position: fixed;
  top: 0;
  left: 0;
  right: 0;
  z-index: 40;
  height: 54px;
  padding: 0 18px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  background: linear-gradient(180deg, rgba(18, 20, 22, 0.86) 0%, rgba(18, 20, 22, 0.46) 100%);
  backdrop-filter: blur(10px);
  border-bottom: 1px solid rgba(126, 195, 66, 0.28);
  color: #f3f7f0;
}

.brand-cluster {
  display: flex;
  align-items: center;
  gap: 10px;
}

.creeper-chip {
  width: 28px;
  height: 28px;
  border-radius: 7px;
  background-color: #7ec342;
  background-image:
    linear-gradient(#1a1d1a, #1a1d1a),
    linear-gradient(#1a1d1a, #1a1d1a),
    linear-gradient(#1a1d1a, #1a1d1a),
    linear-gradient(#1a1d1a, #1a1d1a);
  background-size: 6px 6px, 6px 6px, 6px 6px, 12px 5px;
  background-position: 5px 6px, 17px 6px, 11px 12px, 8px 16px;
  background-repeat: no-repeat;
  box-shadow: 0 0 14px rgba(126, 195, 66, 0.45), inset 0 0 0 1.5px rgba(255, 255, 255, 0.35);
}

.brand-text strong {
  display: block;
  font-size: 13.5px;
  line-height: 1.15;
}

.brand-text span {
  display: block;
  font-size: 9.5px;
  letter-spacing: 0.14em;
  color: #9be05c;
  font-weight: 700;
}

.mode-switcher {
  display: flex;
  background: rgba(255, 255, 255, 0.08);
  padding: 3px;
  border-radius: 999px;
  border: 1px solid rgba(255, 255, 255, 0.14);
}

.mode-switcher button {
  border: none;
  background: transparent;
  color: #cdd8c8;
  font-size: 12px;
  font-weight: 700;
  padding: 6px 14px;
  border-radius: 999px;
  cursor: pointer;
  transition: all 0.18s ease;
}

.mode-switcher button.active {
  background: linear-gradient(180deg, #8ad34b, #65ab2d);
  color: #102005;
  box-shadow: 0 2px 10px rgba(126, 195, 66, 0.4);
}

.top-tools {
  display: flex;
  align-items: center;
  gap: 8px;
}

.pill-btn {
  border: 1px solid rgba(255, 255, 255, 0.18);
  background: rgba(255, 255, 255, 0.08);
  color: #f0f5ee;
  font-size: 12px;
  font-weight: 700;
  padding: 5px 11px;
  border-radius: 999px;
  cursor: pointer;
}

.pill-btn.on {
  border-color: #88d24c;
  color: #a9f06e;
}

.desk-toast {
  position: fixed;
  top: 66px;
  left: 50%;
  transform: translateX(-50%);
  z-index: 45;
  background: rgba(20, 26, 22, 0.92);
  border: 1px solid rgba(138, 211, 75, 0.55);
  color: #eefae4;
  padding: 7px 16px;
  border-radius: 999px;
  font-size: 12.5px;
  font-weight: 700;
  backdrop-filter: blur(8px);
  box-shadow: 0 10px 24px rgba(0, 0, 0, 0.35);
  pointer-events: none;
}

/* --- 3D DESK HUD LAYER --- */
.desk-hud-layer {
  position: fixed;
  inset: 0;
  z-index: 20;
  pointer-events: none;
}

.desk-side-panel {
  position: fixed;
  left: 16px;
  top: 72px;
  width: 176px;
  padding: 12px;
  border-radius: 16px;
  background: rgba(20, 23, 21, 0.8);
  backdrop-filter: blur(12px);
  border: 1px solid rgba(255, 255, 255, 0.14);
  display: flex;
  flex-direction: column;
  gap: 7px;
  pointer-events: auto;
  color: #eef3ec;
}

.panel-title {
  font-size: 11px;
  font-weight: 800;
  color: #9be05c;
  letter-spacing: 0.08em;
  margin-bottom: 2px;
}

.side-btn {
  border: 1px solid rgba(255, 255, 255, 0.12);
  background: rgba(255, 255, 255, 0.07);
  color: #eff4ed;
  font-size: 12px;
  font-weight: 600;
  padding: 7px 10px;
  border-radius: 10px;
  text-align: left;
  cursor: pointer;
  transition: background 0.15s ease, border-color 0.15s ease;
}

.side-btn:hover {
  background: rgba(126, 195, 66, 0.22);
  border-color: rgba(126, 195, 66, 0.6);
}

.side-divider {
  height: 1px;
  background: rgba(255, 255, 255, 0.12);
  margin: 3px 0;
}

.inserted-pill {
  background: rgba(126, 195, 66, 0.14);
  border: 1px solid rgba(126, 195, 66, 0.35);
  border-radius: 10px;
  padding: 7px 9px;
}

.inserted-pill span {
  display: block;
  font-size: 10px;
  color: #a9c698;
}

.inserted-pill strong {
  display: block;
  font-size: 12.5px;
  color: #d8f8bd;
  margin-top: 2px;
}

.desk-bottom-dock {
  position: fixed;
  left: 16px;
  right: 16px;
  bottom: 14px;
  max-width: 1080px;
  margin: 0 auto;
  padding: 12px 14px;
  border-radius: 20px;
  background: rgba(18, 21, 19, 0.84);
  backdrop-filter: blur(14px);
  border: 1px solid rgba(255, 255, 255, 0.15);
  box-shadow: 0 20px 44px rgba(0, 0, 0, 0.45);
  pointer-events: auto;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.shelf-strip {
  display: grid;
  grid-template-columns: repeat(6, minmax(0, 1fr));
  gap: 8px;
}

.shelf-card {
  position: relative;
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px;
  border-radius: 12px;
  border: 1.5px solid rgba(255, 255, 255, 0.12);
  background: rgba(255, 255, 255, 0.06);
  color: #f0f5ee;
  text-align: left;
  cursor: pointer;
  transition: all 0.16s ease;
}

.shelf-card:hover {
  background: rgba(255, 255, 255, 0.13);
  transform: translateY(-2px);
}

.shelf-card.active {
  border-color: #88d24c;
  background: rgba(126, 195, 66, 0.22);
  box-shadow: 0 0 0 1px rgba(136, 210, 76, 0.45);
}

.shelf-card img {
  width: 38px;
  height: 38px;
  border-radius: 8px;
  object-fit: cover;
  flex-shrink: 0;
}

.sc-meta {
  min-width: 0;
}

.sc-meta b {
  display: block;
  font-size: 11.5px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.sc-meta small {
  display: block;
  font-size: 10px;
  color: #aab7a6;
}

.sc-in-badge {
  position: absolute;
  top: -6px;
  right: 6px;
  background: #10c870;
  color: #052113;
  font-size: 9px;
  font-weight: 900;
  padding: 1px 6px;
  border-radius: 999px;
}

.ritual-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}

.ritual-steps {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.ritual-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  border: 1px solid rgba(255, 255, 255, 0.18);
  background: rgba(255, 255, 255, 0.08);
  color: #f0f6ed;
  font-size: 12.5px;
  font-weight: 700;
  padding: 8px 13px;
  border-radius: 11px;
  cursor: pointer;
  transition: all 0.14s ease;
}

.ritual-btn span {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 18px;
  height: 18px;
  border-radius: 50%;
  background: rgba(255, 255, 255, 0.18);
  font-size: 11px;
  font-weight: 900;
}

.ritual-btn:hover {
  background: rgba(255, 255, 255, 0.16);
}

.ritual-btn.lit {
  border-color: #24d0df;
  background: rgba(24, 208, 223, 0.2);
}

.ritual-btn.accent {
  background: linear-gradient(180deg, #86cf48, #5fa328);
  border-color: #a4eb66;
  color: #0d1f04;
}

.ritual-btn.accent span {
  background: rgba(0, 0, 0, 0.2);
  color: #fff;
}

.ritual-btn.subtle {
  color: #ffb8b8;
  border-color: rgba(255, 130, 130, 0.35);
}

.enter-handheld-btn {
  border: none;
  background: linear-gradient(180deg, #28d3e3, #139cb5);
  color: #032229;
  font-size: 13px;
  font-weight: 900;
  padding: 9px 18px;
  border-radius: 12px;
  cursor: pointer;
  box-shadow: 0 6px 18px rgba(20, 180, 204, 0.35);
  transition: transform 0.14s ease;
}

.enter-handheld-btn:hover {
  transform: translateY(-1px);
}

/* Minimal floating corner controls in 3D Play Mode */
.play-hud-hints {
  position: fixed;
  left: 16px;
  right: 16px;
  bottom: 14px;
  z-index: 30;
  display: flex;
  align-items: center;
  justify-content: space-between;
  pointer-events: none;
}

.play-hint-pill {
  pointer-events: auto;
  border: 1px solid rgba(138, 211, 75, 0.45);
  background: rgba(20, 24, 21, 0.84);
  backdrop-filter: blur(10px);
  color: #eaf8df;
  font-size: 12.5px;
  font-weight: 800;
  padding: 8px 14px;
  border-radius: 999px;
  cursor: pointer;
  box-shadow: 0 8px 20px rgba(0, 0, 0, 0.35);
}

.play-hint-pill:hover {
  background: rgba(126, 195, 66, 0.28);
}

.play-kbd-tip {
  background: rgba(20, 24, 21, 0.72);
  backdrop-filter: blur(8px);
  color: rgba(235, 244, 232, 0.78);
  font-size: 11.5px;
  font-weight: 600;
  padding: 6px 13px;
  border-radius: 999px;
  border: 1px solid rgba(255, 255, 255, 0.12);
}

.hud-fade-enter-active,
.hud-fade-leave-active {
  transition: opacity 0.25s ease;
}
.hud-fade-enter-from,
.hud-fade-leave-to {
  opacity: 0;
}

.toast-pop-enter-active,
.toast-pop-leave-active {
  transition: opacity 0.2s ease, transform 0.2s ease;
}
.toast-pop-enter-from,
.toast-pop-leave-to {
  opacity: 0;
  transform: translate(-50%, -8px);
}

@media (max-width: 860px) {
  .shelf-strip {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
  .desk-side-panel,
  .play-kbd-tip,
  .brand-text span {
    display: none;
  }
}
</style>
