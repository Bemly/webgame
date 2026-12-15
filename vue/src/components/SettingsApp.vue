<template>
  <div class="settings-dual">
    <template v-if="screen === 'top'">
      <div class="st-top">
        <div class="st-top-bar">
          <span>⚙️ 本体设置 · New Nintendo 2DS LL</span>
          <span class="ver">Ver. 11.17.0-50J</span>
        </div>
        <div class="st-hero">
          <div class="st-hero-icon">🔧</div>
          <div class="st-hero-info">
            <strong>系统设置 & 主题定制</strong>
            <p>支持切换 3DS 主菜单主题、控制音效与 BGM、开启麦克风吹气旋转，或重播 3DS 开机动效。</p>
            <div class="st-tip">
              💡 社区原版音效替换：可将 <code>cursor.wav</code> / <code>select.wav</code> / <code>boot.wav</code> 等文件放入 <code>vue/public/sfx/</code> 目录自动生效。
            </div>
          </div>
        </div>
      </div>
    </template>

    <template v-else>
      <div class="st-bot">
        <div class="st-list">
          <div class="st-group">
            <label>主菜单主题（Custom Home UI）</label>
            <div class="theme-pills">
              <button
                v-for="t in themes"
                :key="t.id"
                :class="{ active: state.theme === t.id }"
                @click="setTheme(t.id)"
              >
                {{ t.label }}
              </button>
            </div>
          </div>

          <div class="st-group inline">
            <label>主菜单 BGM 氛围音乐</label>
            <button class="toggle-btn" :class="{ on: bgmOn }" @click="$emit('toggle-bgm')">
              {{ bgmOn ? '已开启 ♫' : '已关闭' }}
            </button>
          </div>

          <div class="st-group inline">
            <label>麦克风吹气旋转上屏 Banner</label>
            <button class="toggle-btn" :class="{ on: micEnabled }" @click="$emit('toggle-mic')">
              {{ micEnabled ? '监听中 🎤' : '未开启' }}
            </button>
          </div>

          <div class="st-group inline">
            <label>开机动效预览（3ds-anmboot）</label>
            <button class="toggle-btn action" @click="$emit('replay-boot')">▶ 重播开机动画</button>
          </div>
        </div>

        <div class="st-footer">
          <button class="st-close-btn" @click="closeSettings">✕ 关闭并返回主菜单</button>
        </div>
      </div>
    </template>
  </div>
</template>

<script setup>
import { soundEngine } from '../audio/soundEngine.js'

defineProps({
  screen: String,
  state: Object,
  bgmOn: Boolean,
  micEnabled: Boolean,
})

const emit = defineEmits(['set-theme', 'toggle-bgm', 'toggle-mic', 'replay-boot', 'close'])

const themes = [
  { id: 'creeper', label: '🟩 苦力怕联动绿' },
  { id: 'classic', label: '⬜ 经典 3DS 白' },
  { id: 'dark', label: '⬛ 暗夜黑' },
]

function setTheme(id) {
  soundEngine.playSelect()
  emit('set-theme', id)
}

function closeSettings() {
  soundEngine.playBack()
  emit('close')
}
</script>

<style scoped>
.settings-dual {
  width: 100%;
  height: 100%;
}

.st-top,
.st-bot {
  width: 100%;
  height: 100%;
  background: linear-gradient(180deg, #edf2f7 0%, #dde6ef 100%);
  color: #243447;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.st-top-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 5px 10px;
  background: linear-gradient(180deg, #5d738a, #475b70);
  color: #fff;
  font-size: 11px;
  font-weight: 800;
}

.ver {
  font-family: monospace;
  font-size: 10px;
  opacity: 0.9;
}

.st-hero {
  flex: 1;
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px 14px;
}

.st-hero-icon {
  font-size: 38px;
  background: #ffffff;
  width: 62px;
  height: 62px;
  border-radius: 16px;
  display: flex;
  align-items: center;
  justify-content: center;
  box-shadow: 0 4px 12px rgba(0, 0, 0, 0.12);
}

.st-hero-info {
  flex: 1;
}

.st-hero-info strong {
  font-size: 14px;
  display: block;
  margin-bottom: 4px;
}

.st-hero-info p {
  margin: 0 0 6px;
  font-size: 10.5px;
  line-height: 1.45;
  color: #4a6075;
}

.st-tip {
  background: rgba(255, 255, 255, 0.82);
  border: 1px solid #c3d2e0;
  border-radius: 7px;
  padding: 4px 8px;
  font-size: 9.5px;
  line-height: 1.4;
}

.st-tip code {
  color: #1f6f3b;
  font-weight: 700;
}

.st-list {
  flex: 1;
  padding: 10px 12px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  overflow-y: auto;
}

.st-group {
  background: rgba(255, 255, 255, 0.92);
  border: 1.5px solid #c6d4e2;
  border-radius: 10px;
  padding: 7px 10px;
}

.st-group label {
  display: block;
  font-size: 11px;
  font-weight: 800;
  color: #2f4358;
}

.st-group.inline {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.theme-pills {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 5px;
  margin-top: 6px;
}

.theme-pills button {
  border: 1.5px solid #c5d3e0;
  background: #f5f8fb;
  border-radius: 7px;
  padding: 5px 4px;
  font-size: 10px;
  font-weight: 700;
  cursor: pointer;
  color: #2d3e50;
}

.theme-pills button.active {
  border-color: #54b22e;
  background: #e6f7dc;
  color: #246810;
}

.toggle-btn {
  border: 1.5px solid #b5c7d9;
  background: #eef3f8;
  color: #36495e;
  font-size: 10.5px;
  font-weight: 800;
  padding: 4px 10px;
  border-radius: 999px;
  cursor: pointer;
}

.toggle-btn.on {
  background: #46b554;
  border-color: #349641;
  color: #fff;
}

.toggle-btn.action {
  background: #2b82d6;
  border-color: #206bb3;
  color: #fff;
}

.st-footer {
  padding: 6px 12px;
  background: rgba(255, 255, 255, 0.9);
  border-top: 1px solid #c5d4e2;
}

.st-close-btn {
  width: 100%;
  border: 1.5px solid #aebfd1;
  background: #f4f7fa;
  border-radius: 8px;
  padding: 5px;
  font-size: 11px;
  font-weight: 800;
  color: #2d4054;
  cursor: pointer;
}
</style>
