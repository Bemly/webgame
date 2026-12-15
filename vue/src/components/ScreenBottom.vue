<template>
  <div class="screen-bot-root" :class="'theme-' + state.theme">
    <ActivityLogApp
      v-if="activeApplet === 'activity-log'"
      screen="bottom"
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
      screen="bottom"
      :state="state"
      :bgm-on="bgmOn"
      :mic-enabled="micEnabled"
      @set-theme="$emit('set-theme', $event)"
      @toggle-bgm="$emit('toggle-bgm')"
      @toggle-mic="$emit('toggle-mic')"
      @replay-boot="$emit('replay-boot')"
      @close="$emit('close-applet')"
    />

    <!-- Authentic 3DS Home Menu Bottom Touchscreen -->
    <template v-else>
      <div class="bot-utility-row">
        <div class="util-left">
          <button class="util-ic" title="切换主菜单主题" @click="$emit('cycle-theme')">🎨</button>
          <button class="util-ic" title="放回工作台换卡带" @click="$emit('open-desk')">📦</button>
        </div>

        <div class="util-center">
          <button class="util-ic" title="游戏说明书" @click="$emit('open-manual')">📝</button>
          <button class="util-ic" title="回忆记录帐" @click="$emit('open-applet', 'activity-log')">📊</button>
          <button class="util-ic notif" title="3D 卡盒工作台" @click="$emit('open-desk')">
            🔔<i class="green-dot"></i>
          </button>
          <button class="util-ic" title="本体设置" @click="$emit('open-applet', 'system-settings')">⚙️</button>
        </div>

        <div class="util-zoom">
          <button class="zoom-btn" :disabled="state.gridRows >= 3" title="缩小图标" @click="$emit('change-zoom', 1)">−</button>
          <button class="zoom-btn" :disabled="state.gridRows <= 1" title="放大图标" @click="$emit('change-zoom', -1)">+</button>
        </div>
      </div>

      <div class="title-bubble">
        <div class="bubble-title">{{ selectedItem?.title || '请选择卡带或软件' }}</div>
        <div class="bubble-sub">{{ selectedItem?.subtitle || '点击左侧卡带槽前往 3D 工作台插卡' }}</div>
      </div>

      <div class="icon-grid-viewport">
        <div class="icon-grid" :class="'rows-' + state.gridRows">
          <!-- Slot #1: Physical Game Card Slot -->
          <button
            class="menu-tile card-slot-tile"
            :class="{ selected: selectedIndex === 0, empty: !insertedGame }"
            @click="$emit('select-or-launch', 0)"
            @dblclick="$emit('launch-selected')"
          >
            <span class="cart-notch-tag">CARD</span>
            <template v-if="insertedGame">
              <img :src="insertedGame.cover" :alt="insertedGame.shortTitle" />
              <span class="slot-live-dot"></span>
            </template>
            <template v-else>
              <div class="empty-slot-art">
                <span>🎴</span>
                <small>未插卡</small>
              </div>
            </template>
            <div v-if="selectedIndex === 0" class="cursor-brackets">
              <i class="cb tl"></i><i class="cb tr"></i><i class="cb bl"></i><i class="cb br"></i>
            </div>
          </button>

          <!-- Aggregated Games + System Apps -->
          <button
            v-for="(item, idx) in gridItems.slice(1)"
            :key="item.id"
            class="menu-tile"
            :class="{ selected: selectedIndex === idx + 1, 'is-sys': item.isSystem }"
            @click="$emit('select-or-launch', idx + 1)"
            @dblclick="$emit('launch-selected')"
          >
            <template v-if="item.cover">
              <img :src="item.cover" :alt="item.shortTitle" />
            </template>
            <template v-else>
              <div class="sys-icon" :style="{ background: item.accent }">
                <span>{{ item.id === 'activity-log' ? '📊' : '🔧' }}</span>
              </div>
            </template>
            <span v-if="item.id === 'system-settings'" class="update-dot"></span>
            <div v-if="selectedIndex === idx + 1" class="cursor-brackets">
              <i class="cb tl"></i><i class="cb tr"></i><i class="cb bl"></i><i class="cb br"></i>
            </div>
          </button>
        </div>
      </div>

      <div class="bot-action-bar">
        <button class="bot-act-btn left" @click="$emit('open-manual')">
          {{ selectedIndex === 0 && !insertedGame ? '去 3D 拿卡' : '说明书 / 卡盒' }}
        </button>
        <div class="bot-act-divider"></div>
        <button class="bot-act-btn right" @click="$emit('launch-selected')">
          {{ selectedIndex === 0 && !insertedGame ? '选择卡带' : 'はじめる / 启动' }}
        </button>
      </div>
    </template>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import ActivityLogApp from './ActivityLogApp.vue'
import SettingsApp from './SettingsApp.vue'

const props = defineProps({
  games: { type: Array, required: true },
  gridItems: { type: Array, required: true },
  selectedIndex: { type: Number, default: 0 },
  selectedItem: { type: Object, default: null },
  insertedGameId: { type: String, default: null },
  state: { type: Object, required: true },
  activeApplet: { type: String, default: null },
  activityMode: { type: String, default: 'home' },
  activityFocusedId: { type: String, default: 'minecraft' },
  bgmOn: Boolean,
  micEnabled: Boolean,
})

defineEmits([
  'update:activityMode',
  'update:activityFocusedId',
  'select-or-launch',
  'launch-selected',
  'launch-game',
  'open-manual',
  'open-desk',
  'open-applet',
  'close-applet',
  'cycle-theme',
  'change-zoom',
  'set-theme',
  'toggle-bgm',
  'toggle-mic',
  'replay-boot',
])

const insertedGame = computed(() => props.games.find((g) => g.id === props.insertedGameId) || null)
</script>

<style scoped>
.screen-bot-root {
  width: 420px;
  height: 315px;
  border-radius: 4px;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  user-select: none;
  background:
    radial-gradient(rgba(102, 150, 194, 0.16) 1.2px, transparent 1.2px),
    linear-gradient(180deg, #f2f8fd 0%, #dcecf8 100%);
  background-size: 16px 16px, 100% 100%;
  color: #1f2d3d;
}

.screen-bot-root.theme-creeper {
  background:
    linear-gradient(rgba(82, 158, 46, 0.11) 1px, transparent 1px),
    linear-gradient(90deg, rgba(82, 158, 46, 0.11) 1px, transparent 1px),
    linear-gradient(180deg, #eefbe7 0%, #d4f0c5 100%);
  background-size: 18px 18px, 18px 18px, 100% 100%;
}

.screen-bot-root.theme-dark {
  background:
    radial-gradient(rgba(140, 165, 200, 0.12) 1px, transparent 1px),
    linear-gradient(180deg, #1b222c 0%, #12171f 100%);
  background-size: 16px 16px, 100% 100%;
  color: #e6edf5;
}

.bot-utility-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 6px 8px 4px;
  gap: 4px;
}

.util-left,
.util-center,
.util-zoom {
  display: flex;
  align-items: center;
  gap: 5px;
}

.util-ic {
  position: relative;
  width: 26px;
  height: 24px;
  border-radius: 6px;
  border: 1px solid rgba(110, 140, 168, 0.4);
  background: rgba(255, 255, 255, 0.9);
  font-size: 12px;
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  padding: 0;
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.1);
}

.util-ic:hover {
  transform: translateY(-1px);
  background: #fff;
}

.green-dot {
  position: absolute;
  top: -2px;
  right: -2px;
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #22d35a;
  box-shadow: 0 0 6px #22d35a;
  animation: dotPulse 1.6s ease-in-out infinite;
}

@keyframes dotPulse {
  0%, 100% { opacity: 1; transform: scale(1); }
  50% { opacity: 0.45; transform: scale(0.8); }
}

.zoom-btn {
  width: 24px;
  height: 24px;
  border-radius: 6px;
  border: 1px solid rgba(105, 136, 168, 0.45);
  background: rgba(255, 255, 255, 0.92);
  font-weight: 900;
  font-size: 14px;
  line-height: 1;
  color: #2b4257;
  cursor: pointer;
  padding: 0;
}

.zoom-btn:disabled {
  opacity: 0.35;
  cursor: default;
}

.title-bubble {
  margin: 2px 12px 4px;
  padding: 6px 12px;
  border-radius: 10px;
  background: rgba(255, 255, 255, 0.92);
  border: 1.5px solid rgba(130, 165, 195, 0.42);
  text-align: center;
  box-shadow: 0 2px 6px rgba(0, 0, 0, 0.06);
}

.screen-bot-root.theme-dark .title-bubble {
  background: rgba(34, 43, 56, 0.94);
  border-color: rgba(110, 145, 180, 0.35);
}

.bubble-title {
  font-size: 13px;
  font-weight: 800;
  line-height: 1.25;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.bubble-sub {
  font-size: 10px;
  opacity: 0.72;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.icon-grid-viewport {
  flex: 1;
  overflow-x: auto;
  overflow-y: hidden;
  padding: 6px 12px;
  display: flex;
  align-items: center;
}

.icon-grid {
  display: grid;
  grid-auto-flow: column;
  gap: 10px;
  margin: 0 auto;
}

.icon-grid.rows-1 {
  grid-template-rows: 1fr;
  grid-auto-columns: 90px;
}

.icon-grid.rows-2 {
  grid-template-rows: repeat(2, 68px);
  grid-auto-columns: 68px;
}

.icon-grid.rows-3 {
  grid-template-rows: repeat(3, 48px);
  grid-auto-columns: 48px;
  gap: 7px;
}

.menu-tile {
  position: relative;
  width: 100%;
  height: 100%;
  border-radius: 14px;
  border: 2px solid rgba(255, 255, 255, 0.96);
  background: #ffffff;
  padding: 3px;
  cursor: pointer;
  box-shadow: 0 3px 8px rgba(0, 0, 0, 0.16);
  transition: transform 0.14s ease;
}

.menu-tile:hover {
  transform: translateY(-2px);
}

.menu-tile img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  border-radius: 9px;
  display: block;
}

.card-slot-tile {
  border-top-right-radius: 4px;
  background: linear-gradient(180deg, #e5e9ee, #cfd6de);
}

.cart-notch-tag {
  position: absolute;
  top: -5px;
  left: 5px;
  z-index: 3;
  background: #232a32;
  color: #84eb4c;
  font-size: 7.5px;
  font-weight: 900;
  padding: 1px 4px;
  border-radius: 3px;
  letter-spacing: 0.06em;
}

.slot-live-dot {
  position: absolute;
  right: 4px;
  bottom: 4px;
  width: 9px;
  height: 9px;
  border-radius: 50%;
  background: #10d876;
  border: 1.5px solid #fff;
  box-shadow: 0 0 6px #10d876;
}

.empty-slot-art {
  width: 100%;
  height: 100%;
  border-radius: 8px;
  border: 1.5px dashed #8a99aa;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  font-size: 16px;
  color: #5b6d80;
}

.empty-slot-art small {
  font-size: 8.5px;
  font-weight: 700;
}

.sys-icon {
  width: 100%;
  height: 100%;
  border-radius: 9px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 26px;
  color: #fff;
}

.rows-3 .sys-icon {
  font-size: 18px;
}

.update-dot {
  position: absolute;
  top: -2px;
  right: -2px;
  width: 9px;
  height: 9px;
  border-radius: 50%;
  background: #25db64;
  border: 1.5px solid #fff;
  animation: dotPulse 1.8s ease-in-out infinite;
}

.cursor-brackets {
  position: absolute;
  inset: -5px;
  pointer-events: none;
  animation: cursorBreathe 1.1s ease-in-out infinite;
}

@keyframes cursorBreathe {
  0%, 100% { transform: scale(1); }
  50% { transform: scale(1.05); }
}

.cb {
  position: absolute;
  width: 14px;
  height: 14px;
  border: 3.5px solid #16d2de;
  filter: drop-shadow(0 0 4px rgba(22, 210, 222, 0.75));
}

.cb.tl { top: 0; left: 0; border-right: none; border-bottom: none; border-radius: 6px 0 0 0; }
.cb.tr { top: 0; right: 0; border-left: none; border-bottom: none; border-radius: 0 6px 0 0; }
.cb.bl { bottom: 0; left: 0; border-right: none; border-top: none; border-radius: 0 0 0 6px; }
.cb.br { bottom: 0; right: 0; border-left: none; border-top: none; border-radius: 0 0 6px 0; }

.bot-action-bar {
  height: 34px;
  display: flex;
  align-items: stretch;
  background: rgba(255, 255, 255, 0.94);
  border-top: 1.5px solid rgba(130, 165, 195, 0.45);
}

.screen-bot-root.theme-dark .bot-action-bar {
  background: rgba(28, 36, 48, 0.95);
  border-top-color: rgba(110, 145, 180, 0.3);
}

.bot-act-btn {
  flex: 1;
  border: none;
  background: transparent;
  font-size: 12.5px;
  font-weight: 800;
  color: inherit;
  cursor: pointer;
  transition: background 0.14s ease;
}

.bot-act-btn:hover {
  background: rgba(24, 196, 212, 0.16);
}

.bot-act-btn.right {
  color: #167a3e;
}

.screen-bot-root.theme-dark .bot-act-btn.right {
  color: #7ee35a;
}

.bot-act-divider {
  width: 1.5px;
  background: rgba(130, 165, 195, 0.4);
  margin: 5px 0;
}
</style>
