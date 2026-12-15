<template>
  <transition name="launch-fade">
    <div v-if="game" class="launch-overlay">
      <!-- Phase 1: Cartridge Drop-In & 3DS Launch Splash (inspired by 3ds.mp4 02:03-02:19!) -->
      <div v-if="phase === 'splash'" class="launch-splash">
        <div class="drop-cartridge">
          <div class="dc-body">
            <div class="dc-header">new NINTENDO 3DS</div>
            <img :src="game.cover" :alt="game.title" />
            <div class="dc-code">{{ game.cartCode }}</div>
          </div>
        </div>
        <div class="splash-wave"></div>
        <div class="splash-brand">
          <span class="sb-red">2</span><span class="sb-white">DS LL</span>
          <small>正在加载 {{ game.title }} …</small>
        </div>
      </div>

      <!-- Phase 2: Playable Game Runner Theater -->
      <div v-else class="runner-shell">
        <header class="runner-topbar">
          <div class="runner-game-info">
            <img :src="game.cover" class="runner-thumb" alt="" />
            <div>
              <strong>{{ game.title }}</strong>
              <span>{{ game.engine }} · 本次已玩 {{ elapsedText }}</span>
            </div>
          </div>

          <div class="runner-actions">
            <a class="r-btn" :href="launchUrl" target="_blank" rel="noopener">
              ↗ 新标签页打开
            </a>
            <button class="r-btn" @click="toggleFullscreen">⛶ 全屏</button>
            <button class="r-btn home" @click="closeGame">⌂ HOME 挂起返回</button>
          </div>
        </header>

        <div class="runner-stage" ref="stageRef">
          <iframe
            :src="launchUrl"
            class="game-iframe"
            allow="autoplay; fullscreen; gamepad; pointer-lock; clipboard-read; clipboard-write"
            allowfullscreen
          ></iframe>
        </div>
      </div>
    </div>
  </transition>
</template>

<script setup>
import { ref, computed, watch, onUnmounted } from 'vue'
import { soundEngine } from '../audio/soundEngine.js'

const props = defineProps({
  game: { type: Object, default: null },
  launchUrl: { type: String, default: '' },
})

const emit = defineEmits(['close'])

const phase = ref('splash') // 'splash' | 'running'
const stageRef = ref(null)
const elapsedSec = ref(0)
let splashTimer = null
let sessionTimer = null

const elapsedText = computed(() => {
  const m = Math.floor(elapsedSec.value / 60)
  const s = elapsedSec.value % 60
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
})

function cleanupTimers() {
  if (splashTimer) clearTimeout(splashTimer)
  if (sessionTimer) clearInterval(sessionTimer)
  splashTimer = null
  sessionTimer = null
}

watch(
  () => props.game,
  (g) => {
    cleanupTimers()
    if (!g) return
    phase.value = 'splash'
    elapsedSec.value = 0
    splashTimer = setTimeout(() => {
      phase.value = 'running'
      sessionTimer = setInterval(() => {
        elapsedSec.value += 1
      }, 1000)
    }, 1150)
  },
  { immediate: true }
)

function toggleFullscreen() {
  const el = stageRef.value
  if (!el) return
  if (document.fullscreenElement) {
    document.exitFullscreen?.()
  } else {
    el.requestFullscreen?.()
  }
}

function closeGame() {
  soundEngine.playBack()
  const played = elapsedSec.value
  cleanupTimers()
  emit('close', played)
}

onUnmounted(cleanupTimers)
</script>

<style scoped>
.launch-overlay {
  position: fixed;
  inset: 0;
  z-index: 800;
  background: #0a0b0e;
  display: flex;
  flex-direction: column;
}

/* Cartridge drop-in transition inspired by 3ds.mp4! */
.launch-splash {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  position: relative;
  overflow: hidden;
  background: radial-gradient(circle at 50% 45%, #191d24 0%, #07080b 75%);
}

.drop-cartridge {
  animation: cartDrop 0.95s cubic-bezier(0.22, 1, 0.36, 1) forwards;
  z-index: 3;
}

@keyframes cartDrop {
  0% {
    opacity: 0;
    transform: translateY(-190px) scale(0.8) rotateX(35deg);
  }
  48% {
    opacity: 1;
    transform: translateY(0) scale(1.04) rotateX(0deg);
  }
  72% {
    transform: translateY(-10px) scale(0.98);
  }
  100% {
    opacity: 0.9;
    transform: translateY(140px) scale(0.75);
  }
}

.dc-body {
  width: 144px;
  background: #d8dde3;
  border-radius: 10px 4px 10px 18px;
  padding: 8px;
  box-shadow: 0 18px 40px rgba(0, 0, 0, 0.65);
  display: flex;
  flex-direction: column;
  gap: 4px;
  text-align: center;
}

.dc-header {
  font-size: 9px;
  font-weight: 900;
  color: #20262e;
  background: #f5f7fa;
  border-radius: 4px 4px 0 0;
  padding: 3px;
}

.dc-body img {
  width: 100%;
  aspect-ratio: 1;
  object-fit: cover;
  border-radius: 4px;
}

.dc-code {
  font-family: monospace;
  font-size: 9px;
  font-weight: 700;
  color: #343d48;
}

.splash-wave {
  position: absolute;
  width: 120vw;
  height: 110px;
  border-radius: 50%;
  border: 14px solid rgba(227, 35, 44, 0.32);
  filter: blur(8px);
  animation: wavePulse 1.1s ease-out forwards;
}

@keyframes wavePulse {
  from { transform: scale(0.6); opacity: 0; }
  to { transform: scale(1.3); opacity: 0.7; }
}

.splash-brand {
  position: absolute;
  bottom: 22%;
  text-align: center;
  z-index: 4;
}

.sb-red {
  font-size: 32px;
  font-weight: 900;
  color: #e3232c;
}

.sb-white {
  font-size: 32px;
  font-weight: 900;
  color: #ffffff;
}

.splash-brand small {
  display: block;
  margin-top: 6px;
  color: #9ba8b8;
  font-size: 13px;
}

/* Game Runner Theater */
.runner-shell {
  flex: 1;
  display: flex;
  flex-direction: column;
  width: 100%;
  height: 100%;
}

.runner-topbar {
  height: 50px;
  padding: 0 14px;
  background: linear-gradient(180deg, #1b222a, #12171d);
  border-bottom: 1px solid rgba(126, 195, 66, 0.35);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  color: #eef3f8;
}

.runner-game-info {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.runner-thumb {
  width: 32px;
  height: 32px;
  border-radius: 7px;
  object-fit: cover;
  border: 1.5px solid #7ec342;
}

.runner-game-info strong {
  display: block;
  font-size: 13.5px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.runner-game-info span {
  display: block;
  font-size: 11px;
  color: #95a4b5;
}

.runner-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}

.r-btn {
  border: 1px solid rgba(255, 255, 255, 0.16);
  background: rgba(255, 255, 255, 0.08);
  color: #eef4fa;
  font-size: 12px;
  font-weight: 700;
  padding: 6px 12px;
  border-radius: 8px;
  cursor: pointer;
  text-decoration: none;
  transition: background 0.15s ease;
}

.r-btn:hover {
  background: rgba(255, 255, 255, 0.16);
}

.r-btn.home {
  background: linear-gradient(180deg, #7ec342, #5da027);
  border-color: #94dc56;
  color: #0d1d04;
}

.runner-stage {
  flex: 1;
  position: relative;
  background: #000;
}

.game-iframe {
  width: 100%;
  height: 100%;
  border: none;
  display: block;
}

.launch-fade-enter-active,
.launch-fade-leave-active {
  transition: opacity 0.25s ease;
}
.launch-fade-enter-from,
.launch-fade-leave-to {
  opacity: 0;
}
</style>
