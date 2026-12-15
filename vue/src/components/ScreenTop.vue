<template>
  <div class="screen-top-root" :class="'theme-' + state.theme">
    <!-- Applet Override: Activity Log or System Settings -->
    <ActivityLogApp
      v-if="activeApplet === 'activity-log'"
      screen="top"
      :games="games"
      :state="state"
      :mode="activityMode"
      :focused-id="activityFocusedId"
      @update:mode="$emit('update:activityMode', $event)"
      @update:focused-id="$emit('update:activityFocusedId', $event)"
      @close="$emit('close-applet')"
      @launch="$emit('launch-game', $event)"
    />
    <SettingsApp
      v-else-if="activeApplet === 'system-settings'"
      screen="top"
      :state="state"
      :bgm-on="bgmOn"
      :mic-enabled="micEnabled"
      @set-theme="$emit('set-theme', $event)"
      @toggle-bgm="$emit('toggle-bgm')"
      @toggle-mic="$emit('toggle-mic')"
      @replay-boot="$emit('replay-boot')"
      @close="$emit('close-applet')"
    />

    <!-- Standard 3DS Home Menu Upper Screen -->
    <template v-else>
      <div class="status-bar">
        <div class="status-left">
          <span class="wifi-badge"><i class="dot"></i>无线 ON</span>
          <span class="coins-badge" title="游戏金币">🪙 {{ state.playCoins }}</span>
        </div>
        <div class="status-right">
          <span class="clock-text">{{ clockLabel }}</span>
          <span class="battery-icon" title="电量 100%"><span class="bat-level"></span></span>
        </div>
      </div>

      <div class="top-banner-area">
        <TopBanner3D
          ref="bannerRef"
          :item="selectedItem"
          :is-inserted="Boolean(selectedItem && selectedItem.id === insertedGameId)"
          :mic-enabled="micEnabled"
        />
      </div>

      <div class="top-bottom-hint">
        <span>L/R 返回 3D 卡盒工作台</span>
        <span v-if="insertedGame">卡槽: {{ insertedGame.shortTitle }}</span>
        <span v-else>卡槽: 未插入</span>
      </div>
    </template>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onUnmounted } from 'vue'
import TopBanner3D from './TopBanner3D.vue'
import ActivityLogApp from './ActivityLogApp.vue'
import SettingsApp from './SettingsApp.vue'

const props = defineProps({
  games: { type: Array, required: true },
  state: { type: Object, required: true },
  selectedItem: { type: Object, default: null },
  insertedGameId: { type: String, default: null },
  activeApplet: { type: String, default: null },
  activityMode: { type: String, default: 'home' },
  activityFocusedId: { type: String, default: 'minecraft' },
  bgmOn: Boolean,
  micEnabled: Boolean,
})

defineEmits([
  'update:activityMode',
  'update:activityFocusedId',
  'close-applet',
  'launch-game',
  'set-theme',
  'toggle-bgm',
  'toggle-mic',
  'replay-boot',
])

const bannerRef = ref(null)
const now = ref(new Date())
let clockTimer = null

const insertedGame = computed(() => props.games.find((g) => g.id === props.insertedGameId) || null)

const clockLabel = computed(() => {
  const d = now.value
  const w = ['日', '一', '二', '三', '四', '五', '六'][d.getDay()]
  return `${d.getMonth() + 1}/${d.getDate()}(${w}) ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`
})

function triggerBlow(power = 1.25) {
  bannerRef.value?.triggerBlow(power)
}

onMounted(() => {
  clockTimer = setInterval(() => {
    now.value = new Date()
  }, 10000)
})

onUnmounted(() => {
  if (clockTimer) clearInterval(clockTimer)
})

defineExpose({ triggerBlow })
</script>

<style scoped>
.screen-top-root {
  width: 500px;
  height: 300px;
  border-radius: 5px;
  overflow: hidden;
  background: #e5f3fc;
  display: flex;
  flex-direction: column;
  user-select: none;
  box-shadow: inset 0 0 0 1px rgba(0, 0, 0, 0.35);
}

.status-bar {
  height: 28px;
  padding: 0 12px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  background: rgba(255, 255, 255, 0.88);
  border-bottom: 1px solid rgba(130, 165, 195, 0.35);
  font-size: 12.5px;
  font-weight: 800;
  color: #273649;
  z-index: 4;
}

.status-left,
.status-right {
  display: flex;
  align-items: center;
  gap: 10px;
}

.wifi-badge {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  color: #248844;
}

.wifi-badge .dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #2bc45d;
  box-shadow: 0 0 6px #2bc45d;
}

.coins-badge {
  color: #a66c00;
}

.battery-icon {
  width: 22px;
  height: 11px;
  border: 1.5px solid #2c6ea4;
  border-radius: 2px;
  padding: 1.5px;
  position: relative;
  display: inline-flex;
}

.battery-icon::after {
  content: '';
  position: absolute;
  right: -4px;
  top: 2.5px;
  width: 2.5px;
  height: 6px;
  background: #2c6ea4;
  border-radius: 0 1px 1px 0;
}

.bat-level {
  width: 100%;
  height: 100%;
  background: #36a9f4;
  border-radius: 1px;
}

.top-banner-area {
  flex: 1;
  position: relative;
  overflow: hidden;
}

.top-bottom-hint {
  height: 22px;
  padding: 0 12px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 11px;
  font-weight: 700;
  color: #3d5268;
  background: rgba(255, 255, 255, 0.84);
  border-top: 1px solid rgba(130, 165, 195, 0.28);
  z-index: 4;
}
</style>
