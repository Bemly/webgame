<template>
  <transition name="boot-fade">
    <div v-if="visible" class="boot-overlay" @click="skip">
      <!-- Dual-screen inspired boot visual (matches 3ds.mp4 + Epic0522/3ds-anmboot!) -->
      <div class="boot-stage">
        <div class="boot-ribbon ribbon-1"></div>
        <div class="boot-ribbon ribbon-2"></div>
        <div class="boot-ribbon ribbon-3"></div>

        <div class="boot-logo-wrap">
          <div class="boot-new-row">
            <span class="sunburst left">
              <i v-for="n in 4" :key="'l' + n" :class="'ray-' + n"></i>
            </span>
            <span class="boot-new-text">new</span>
            <span class="sunburst right">
              <i v-for="n in 4" :key="'r' + n" :class="'ray-' + n"></i>
            </span>
          </div>
          <div class="boot-main-row">
            <span class="boot-nintendo">NINTENDO</span>
            <span class="boot-dual-icon">
              <span class="scr-top"></span>
              <span class="scr-bot"></span>
            </span>
            <span class="boot-two">2</span>
            <span class="boot-ds">DS</span>
            <span class="boot-ll">LL</span>
          </div>
          <div class="boot-sub">MINECRAFT CREEPER EDITION · WEBGAME HUB</div>
        </div>

        <div class="boot-skip">点击任意处跳过</div>
      </div>
    </div>
  </transition>
</template>

<script setup>
import { onMounted, onUnmounted } from 'vue'

const props = defineProps({
  visible: Boolean,
})
const emit = defineEmits(['done'])

let timer = null

function skip() {
  if (timer) clearTimeout(timer)
  emit('done')
}

onMounted(() => {
  if (props.visible) {
    timer = setTimeout(() => emit('done'), 2400)
  }
})

onUnmounted(() => {
  if (timer) clearTimeout(timer)
})
</script>

<style scoped>
.boot-overlay {
  position: fixed;
  inset: 0;
  z-index: 900;
  background: radial-gradient(circle at 50% 45%, #17191f 0%, #060709 75%);
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  overflow: hidden;
  user-select: none;
}

.boot-stage {
  position: relative;
  width: 100%;
  height: 100%;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
}

/* Signature 3DS crimson translucent sweeping wave ribbons (from 3ds.mp4!) */
.boot-ribbon {
  position: absolute;
  width: 160vw;
  height: 140px;
  border-radius: 50%;
  border: 22px solid rgba(208, 28, 38, 0.24);
  filter: blur(8px);
  pointer-events: none;
  animation: ribbonSweep 2.4s cubic-bezier(0.22, 1, 0.36, 1) forwards;
}

.ribbon-1 {
  top: 18%;
  left: -30vw;
  transform: rotate(-8deg);
}

.ribbon-2 {
  bottom: 16%;
  right: -30vw;
  border-color: rgba(126, 195, 66, 0.18);
  transform: rotate(7deg);
  animation-delay: 0.15s;
}

.ribbon-3 {
  top: 42%;
  left: -20vw;
  height: 80px;
  border-width: 12px;
  border-color: rgba(235, 42, 54, 0.32);
  animation-delay: 0.08s;
}

@keyframes ribbonSweep {
  0% {
    opacity: 0;
    transform: translateX(-22vw) scaleY(0.6) rotate(-6deg);
  }
  45% {
    opacity: 1;
  }
  100% {
    opacity: 0.25;
    transform: translateX(18vw) scaleY(1.15) rotate(-3deg);
  }
}

.boot-logo-wrap {
  position: relative;
  z-index: 2;
  display: flex;
  flex-direction: column;
  align-items: center;
  animation: logoReveal 1.3s cubic-bezier(0.16, 1, 0.3, 1) forwards;
}

@keyframes logoReveal {
  0% {
    opacity: 0;
    transform: scale(0.86);
    filter: blur(8px);
  }
  55% {
    opacity: 1;
    filter: blur(0);
  }
  100% {
    opacity: 1;
    transform: scale(1);
  }
}

.boot-new-row {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: -6px;
  align-self: flex-start;
  margin-left: 6px;
}

.boot-new-text {
  font-family: 'M PLUS Rounded 1c', sans-serif;
  font-size: clamp(24px, 4vw, 38px);
  font-weight: 800;
  color: #f4f6f9;
  letter-spacing: -0.02em;
}

.sunburst {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.sunburst i {
  display: block;
  width: 10px;
  height: 4px;
  border-radius: 2px;
}

.sunburst.left .ray-1 { background: #e84c3d; transform: rotate(28deg); }
.sunburst.left .ray-2 { background: #f39c12; transform: rotate(10deg); }
.sunburst.left .ray-3 { background: #2ecc71; transform: rotate(-10deg); }
.sunburst.left .ray-4 { background: #3498db; transform: rotate(-28deg); }

.sunburst.right .ray-1 { background: #3498db; transform: rotate(-28deg); }
.sunburst.right .ray-2 { background: #2ecc71; transform: rotate(-10deg); }
.sunburst.right .ray-3 { background: #f39c12; transform: rotate(10deg); }
.sunburst.right .ray-4 { background: #e84c3d; transform: rotate(28deg); }

.boot-main-row {
  display: flex;
  align-items: baseline;
  gap: 6px;
}

.boot-nintendo {
  font-family: 'M PLUS Rounded 1c', 'Noto Sans SC', sans-serif;
  font-size: clamp(22px, 3.6vw, 34px);
  font-weight: 700;
  color: #dce2ea;
  letter-spacing: 0.08em;
}

.boot-dual-icon {
  display: inline-flex;
  flex-direction: column;
  gap: 3px;
  margin: 0 2px;
  transform: translateY(-2px);
}

.boot-dual-icon span {
  display: block;
  width: 16px;
  height: 11px;
  border: 2.5px solid #8a94a2;
  border-radius: 2px;
}

.boot-two {
  font-family: 'M PLUS Rounded 1c', sans-serif;
  font-size: clamp(38px, 6.2vw, 62px);
  font-weight: 800;
  color: #e3232c;
  text-shadow: 0 0 24px rgba(227, 35, 44, 0.55);
  line-height: 1;
}

.boot-ds {
  font-family: 'M PLUS Rounded 1c', sans-serif;
  font-size: clamp(38px, 6.2vw, 62px);
  font-weight: 800;
  color: #ffffff;
  line-height: 1;
}

.boot-ll {
  font-family: 'M PLUS Rounded 1c', sans-serif;
  font-size: clamp(22px, 3.4vw, 34px);
  font-weight: 700;
  color: #c2ccd8;
  margin-left: 2px;
}

.boot-sub {
  margin-top: 16px;
  font-size: 12px;
  letter-spacing: 0.24em;
  color: #84cc48;
  font-weight: 700;
  opacity: 0;
  animation: fadeUp 0.7s ease 0.55s forwards;
}

@keyframes fadeUp {
  from { opacity: 0; transform: translateY(8px); }
  to { opacity: 0.92; transform: translateY(0); }
}

.boot-skip {
  position: absolute;
  bottom: 28px;
  font-size: 12px;
  color: rgba(255, 255, 255, 0.36);
  letter-spacing: 0.1em;
}

.boot-fade-enter-active,
.boot-fade-leave-active {
  transition: opacity 0.45s ease;
}

.boot-fade-enter-from,
.boot-fade-leave-to {
  opacity: 0;
}
</style>
