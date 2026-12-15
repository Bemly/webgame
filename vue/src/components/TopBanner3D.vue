<template>
  <div
    class="banner-stage"
    :class="['theme-' + (item?.bannerTheme || 'minecraft'), { blowing: isBlowing }]"
    @pointerdown="onPointerDown"
    @pointermove="onPointerMove"
    @pointerup="onPointerUp"
  >
    <!-- Soft sky/ambient backdrop particles -->
    <div class="banner-bg-glow"></div>
    <div class="banner-grid-lines"></div>

    <!-- Floating 3D Banner Diorama (rotates & lifts with inertia on blow/swipe — just like 3ds.mp4!) -->
    <div class="diorama-wrap" :style="dioramaStyle">
      <!-- Special System Banners matching 3ds.mp4 -->
      <template v-if="item?.id === 'system-settings'">
        <div class="wrench-3d">
          <div class="wrench-ring"></div>
          <div class="wrench-shaft"></div>
          <div class="wrench-jaw"></div>
        </div>
        <div class="mini-orbit-icons">
          <span>🌐</span>
          <span>🎨</span>
          <span>🔊</span>
          <span>⚙️</span>
        </div>
        <div class="banner-title-plate system">本体设置 · SYSTEM</div>
      </template>

      <template v-else-if="item?.id === 'activity-log'">
        <div class="notebook-banner">
          <div class="nb-sheet">
            <div class="nb-title">回忆记录帐</div>
            <div class="nb-bars">
              <i style="height: 45%"></i>
              <i style="height: 78%"></i>
              <i style="height: 60%"></i>
              <i style="height: 92%"></i>
              <i style="height: 52%"></i>
            </div>
          </div>
          <div class="nb-pencil">✏️</div>
        </div>
      </template>

      <!-- Minecraft Voxel Floating Island Diorama (matching uploaded photo #3!) -->
      <template v-else-if="item?.id === 'minecraft'">
        <div class="mc-diorama">
          <div class="mc-logo-slab">
            <span class="mc-jp">マインクラフト</span>
            <span class="mc-main">MINECRAFT</span>
            <span class="mc-sub">NEW NINTENDO 3DS EDITION</span>
          </div>
          <div class="mc-island-stack">
            <div class="mc-cover-cube">
              <img :src="item.cover" alt="Minecraft" draggable="false" />
            </div>
            <div class="mc-grass-slab"></div>
            <div class="mc-dirt-slab"></div>
            <div class="mc-water-ring"></div>
          </div>
        </div>
      </template>

      <!-- Rich 3D Floating Emblem Card for all other games -->
      <template v-else-if="item">
        <div class="game-diorama">
          <div class="game-halo" :style="{ background: item.accent }"></div>
          <div class="game-card-3d" :style="{ borderColor: item.accent }">
            <img :src="item.cover" :alt="item.title" draggable="false" />
            <div class="card-gloss"></div>
            <span v-if="isInserted" class="inserted-ribbon">卡带已插入</span>
          </div>
          <div class="game-title-pill">
            <strong>{{ item.shortTitle }}</strong>
            <span>{{ item.genre }} · {{ item.size }}</span>
          </div>
        </div>
      </template>
    </div>

    <!-- Floating Blow Hint Pill -->
    <button
      class="blow-btn"
      type="button"
      title="吹气旋转上屏 Banner（模仿 3DS 麦克风吹气惯性动效）"
      @click.stop="triggerBlow(1.25)"
    >
      💨 吹气旋转
    </button>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onUnmounted, watch } from 'vue'
import { soundEngine } from '../audio/soundEngine.js'

const props = defineProps({
  item: Object,
  isInserted: Boolean,
  micEnabled: Boolean,
})

// Physics state for authentic 3ds.mp4 blow-to-spin + inertia decay!
const rotY = ref(0)
const velY = ref(0)
const liftY = ref(0)
const velLift = ref(0)
const isBlowing = ref(false)
let dragging = false
let lastX = 0
let rafId = null
let lastTs = performance.now()

// Optional real Web Audio microphone blow detector
let micStream = null
let micAnalyser = null
let micData = null

function triggerBlow(power = 1.0) {
  isBlowing.value = true
  // Upward lift impulse first, then fast spin — exact inertia behavior described in 3ds.mp4!
  velLift.value = Math.min(26, velLift.value + 14 * power)
  velY.value = Math.min(24, velY.value + (11 + Math.random() * 4) * power)
  soundEngine.playBlow()
  setTimeout(() => {
    isBlowing.value = false
  }, 260)
}

function onPointerDown(e) {
  dragging = true
  lastX = e.clientX
}
function onPointerMove(e) {
  if (!dragging) return
  const dx = e.clientX - lastX
  lastX = e.clientX
  velY.value += dx * 0.08
}
function onPointerUp() {
  dragging = false
}

async function setupMic(enable) {
  if (!enable) {
    if (micStream) {
      micStream.getTracks().forEach((t) => t.stop())
      micStream = null
      micAnalyser = null
    }
    return
  }
  try {
    micStream = await navigator.mediaDevices.getUserMedia({ audio: true })
    const AC = window.AudioContext || window.webkitAudioContext
    const ctx = new AC()
    const src = ctx.createMediaStreamSource(micStream)
    micAnalyser = ctx.createAnalyser()
    micAnalyser.fftSize = 256
    src.connect(micAnalyser)
    micData = new Uint8Array(micAnalyser.frequencyBinCount)
  } catch {
    // User denied mic permission; manual blow button & swipe still work
  }
}

watch(
  () => props.micEnabled,
  (val) => setupMic(val)
)

watch(
  () => props.item?.id,
  () => {
    // Gentle entrance spin when switching games on Home Menu
    velLift.value = 6.5
    velY.value = 5.5
  }
)

function step(ts) {
  const dt = Math.min(0.05, (ts - lastTs) / 1000)
  lastTs = ts

  // Check real mic blow level if enabled
  if (micAnalyser && micData) {
    micAnalyser.getByteTimeDomainData(micData)
    let sum = 0
    for (let i = 0; i < micData.length; i++) {
      const v = (micData[i] - 128) / 128
      sum += v * v
    }
    const rms = Math.sqrt(sum / micData.length)
    if (rms > 0.16) {
      velLift.value = Math.min(22, velLift.value + rms * 28 * dt * 10)
      velY.value = Math.min(22, velY.value + rms * 34 * dt * 10)
    }
  }

  // Spring back lift toward 0 with smooth gravity
  velLift.value += (-liftY.value * 36 - velLift.value * 6.5) * dt
  liftY.value = Math.max(0, Math.min(24, liftY.value + velLift.value * dt))

  // Smooth rotational inertia decay + gentle idle sway
  velY.value *= Math.pow(0.18, dt)
  if (Math.abs(velY.value) < 0.05) {
    // Slowly return toward front-facing gentle idle sway
    const idleTarget = Math.sin(ts * 0.0014) * 11
    const norm = ((rotY.value + 180) % 360 + 360) % 360 - 180
    rotY.value = norm + (idleTarget - norm) * Math.min(1, dt * 2.5)
  } else {
    rotY.value += velY.value * 24 * dt
  }

  rafId = requestAnimationFrame(step)
}

const dioramaStyle = computed(() => ({
  transform: `translateY(${-liftY.value.toFixed(1)}px) rotateY(${rotY.value.toFixed(1)}deg)`,
}))

onMounted(() => {
  rafId = requestAnimationFrame(step)
  if (props.micEnabled) setupMic(true)
})

onUnmounted(() => {
  if (rafId) cancelAnimationFrame(rafId)
  setupMic(false)
})

defineExpose({ triggerBlow })
</script>

<style scoped>
.banner-stage {
  position: relative;
  width: 100%;
  height: 100%;
  perspective: 720px;
  display: flex;
  align-items: center;
  justify-content: center;
  overflow: hidden;
  cursor: grab;
  user-select: none;
  background: linear-gradient(180deg, #dff1fb 0%, #f1f9fe 52%, #cce5f5 100%);
}

.banner-stage.theme-blacksouls1,
.banner-stage.theme-blacksouls2 {
  background: radial-gradient(circle at 50% 42%, #3a2335 0%, #19131d 72%, #0e0b12 100%);
}

.banner-stage.theme-casino {
  background: radial-gradient(circle at 50% 42%, #4a1e24 0%, #241018 72%, #13080c 100%);
}

.banner-stage.theme-tenmao1,
.banner-stage.theme-tenmao2 {
  background: linear-gradient(180deg, #efe4fb 0%, #fbf6ff 55%, #d9d6f8 100%);
}

.banner-stage.theme-activity {
  background: linear-gradient(180deg, #e5f5ec 0%, #f7fcf9 55%, #d2ecde 100%);
}

.banner-grid-lines {
  position: absolute;
  inset: 0;
  background-image:
    linear-gradient(rgba(120, 155, 190, 0.11) 1px, transparent 1px),
    linear-gradient(90deg, rgba(120, 155, 190, 0.11) 1px, transparent 1px);
  background-size: 16px 16px;
  pointer-events: none;
}

.diorama-wrap {
  position: relative;
  z-index: 2;
  transform-style: preserve-3d;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  will-change: transform;
}

/* Minecraft Island Banner (faithful to photo #3!) */
.mc-diorama {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
}

.mc-logo-slab {
  display: flex;
  flex-direction: column;
  align-items: center;
  text-align: center;
  margin-bottom: -4px;
  z-index: 3;
}

.mc-jp {
  font-size: 9px;
  font-weight: 800;
  color: #3d6cb9;
  letter-spacing: 0.08em;
}

.mc-main {
  font-family: 'M PLUS Rounded 1c', sans-serif;
  font-size: 24px;
  font-weight: 900;
  letter-spacing: 0.06em;
  color: #d7dde4;
  text-shadow:
    0 2px 0 #48505a,
    0 4px 0 #23282e,
    0 6px 10px rgba(0, 0, 0, 0.35);
  -webkit-text-stroke: 1px #1d2228;
  line-height: 1;
}

.mc-sub {
  margin-top: 2px;
  background: #1d232b;
  color: #eef4fa;
  font-size: 7.5px;
  font-weight: 800;
  padding: 1.5px 7px;
  border-radius: 3px;
  letter-spacing: 0.08em;
}

.mc-island-stack {
  display: flex;
  flex-direction: column;
  align-items: center;
  margin-top: 2px;
}

.mc-cover-cube {
  width: 96px;
  height: 62px;
  border-radius: 6px;
  overflow: hidden;
  border: 2px solid #59a82f;
  box-shadow: 0 6px 14px rgba(0, 0, 0, 0.28);
}

.mc-cover-cube img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.mc-grass-slab {
  width: 112px;
  height: 7px;
  background: linear-gradient(90deg, #56a82d, #74c442, #4d9a28);
  border-radius: 2px;
  margin-top: -2px;
}

.mc-dirt-slab {
  width: 102px;
  height: 9px;
  background: linear-gradient(90deg, #6d4728, #835634, #5c3a20);
  border-radius: 0 0 4px 4px;
}

.mc-water-ring {
  width: 138px;
  height: 12px;
  margin-top: -3px;
  border-radius: 999px;
  background: linear-gradient(180deg, #2788f5, #1258c4);
  box-shadow: 0 4px 10px rgba(18, 88, 196, 0.35);
}

/* Generic 3D Game Banner Card */
.game-diorama {
  position: relative;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
}

.game-halo {
  position: absolute;
  width: 145px;
  height: 145px;
  border-radius: 50%;
  filter: blur(30px);
  opacity: 0.32;
  pointer-events: none;
}

.game-card-3d {
  position: relative;
  width: 124px;
  height: 104px;
  border-radius: 12px;
  overflow: hidden;
  border: 2.5px solid #ffffff;
  box-shadow: 0 10px 22px rgba(0, 0, 0, 0.35);
  background: #14171f;
}

.game-card-3d img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.card-gloss {
  position: absolute;
  inset: 0;
  background: linear-gradient(135deg, rgba(255, 255, 255, 0.32) 0%, transparent 48%);
  pointer-events: none;
}

.inserted-ribbon {
  position: absolute;
  right: 5px;
  top: 5px;
  background: rgba(16, 185, 129, 0.94);
  color: #fff;
  font-size: 9px;
  font-weight: 800;
  padding: 2px 6px;
  border-radius: 999px;
  box-shadow: 0 2px 6px rgba(0, 0, 0, 0.3);
}

.game-title-pill {
  display: flex;
  flex-direction: column;
  align-items: center;
  background: rgba(255, 255, 255, 0.88);
  backdrop-filter: blur(6px);
  padding: 3px 14px;
  border-radius: 999px;
  box-shadow: 0 3px 10px rgba(0, 0, 0, 0.14);
}

.game-title-pill strong {
  font-size: 13px;
  color: #18202c;
  line-height: 1.2;
}

.game-title-pill span {
  font-size: 9.5px;
  color: #5b6b7d;
  font-weight: 600;
}

/* System Settings Wrench 3D Banner (from 3ds.mp4!) */
.wrench-3d {
  position: relative;
  width: 64px;
  height: 64px;
  display: flex;
  align-items: center;
  justify-content: center;
  transform: rotate(-32deg);
  filter: drop-shadow(0 8px 10px rgba(0, 0, 0, 0.25));
}

.wrench-shaft {
  width: 14px;
  height: 54px;
  border-radius: 7px;
  background: linear-gradient(90deg, #546170, #a2b0c0, #485361);
}

.wrench-ring {
  position: absolute;
  top: -2px;
  width: 30px;
  height: 30px;
  border-radius: 50%;
  border: 7px solid #606e7e;
  border-top-color: transparent;
}

.mini-orbit-icons {
  display: flex;
  gap: 10px;
  margin-top: 6px;
  font-size: 14px;
}

.banner-title-plate.system {
  margin-top: 6px;
  font-size: 13px;
  font-weight: 800;
  color: #2c3e50;
  background: rgba(255, 255, 255, 0.86);
  padding: 2px 14px;
  border-radius: 999px;
}

/* Activity Log Notebook Banner (from 3ds.mp4!) */
.notebook-banner {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: center;
}

.nb-sheet {
  width: 146px;
  height: 92px;
  background: #ffffff;
  border: 2px solid #9bd1b3;
  border-radius: 10px;
  padding: 8px 10px;
  box-shadow: 0 8px 18px rgba(32, 92, 62, 0.18);
  display: flex;
  flex-direction: column;
  justify-content: space-between;
}

.nb-title {
  font-size: 13px;
  font-weight: 900;
  color: #1f7a4c;
  text-align: center;
}

.nb-bars {
  display: flex;
  align-items: flex-end;
  justify-content: space-around;
  height: 44px;
  border-bottom: 2px solid #cce7d8;
  padding-bottom: 2px;
}

.nb-bars i {
  display: block;
  width: 14px;
  border-radius: 3px 3px 0 0;
  background: linear-gradient(180deg, #3ac977, #229254);
}

.nb-pencil {
  position: absolute;
  right: -12px;
  bottom: -6px;
  font-size: 26px;
  filter: drop-shadow(0 4px 6px rgba(0, 0, 0, 0.25));
}

.blow-btn {
  position: absolute;
  right: 8px;
  bottom: 6px;
  z-index: 6;
  border: none;
  border-radius: 999px;
  padding: 3px 9px;
  font-size: 10px;
  font-weight: 700;
  color: #1e3a5f;
  background: rgba(255, 255, 255, 0.8);
  backdrop-filter: blur(4px);
  box-shadow: 0 2px 6px rgba(0, 0, 0, 0.15);
  cursor: pointer;
  transition: transform 0.12s ease, background 0.15s ease;
}

.blow-btn:hover {
  background: #ffffff;
  transform: scale(1.06);
}

.blow-btn:active {
  transform: scale(0.95);
}
</style>
