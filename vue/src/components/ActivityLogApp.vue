<template>
  <div class="applet-dual">
    <!-- Rendered via named slots into Top & Bottom screens! -->
    <template v-if="screen === 'top'">
      <div class="al-top">
        <div class="al-header-bar">
          <span class="al-pencil-icon">📝</span>
          <span class="al-title">回忆记录帐 · {{ mode === 'daily' ? '每天的记录' : mode === 'library' ? '软件图鉴' : '总览' }}</span>
          <span class="al-date">{{ todayLabel }}</span>
        </div>

        <div v-if="mode === 'home'" class="al-summary-grid">
          <div class="al-notebook-card">
            <div class="al-row"><span>累计游玩时长</span><strong>{{ formatDuration(totalSeconds) }}</strong></div>
            <div class="al-row"><span>总启动次数</span><strong>{{ totalLaunches }} 次</strong></div>
            <div class="al-row"><span>收集卡带数</span><strong>{{ games.length }} 张</strong></div>
            <div class="al-row"><span>游戏金币</span><strong>🪙 {{ state.playCoins }}</strong></div>
          </div>
          <div class="al-mini-chart">
            <div class="chart-caption">各作品时长占比</div>
            <div class="bars-row">
              <div v-for="g in rankedGames.slice(0, 5)" :key="g.id" class="bar-col">
                <div class="bar-fill" :style="{ height: barPercent(g.seconds) + '%', background: g.accent }"></div>
                <span>{{ tinyLabel(g) }}</span>
              </div>
            </div>
          </div>
        </div>

        <div v-else-if="mode === 'daily'" class="al-daily-top">
          <div class="daily-banner">今日累计：{{ formatDuration(todayTotal) }} · 共 {{ todayGames.length }} 款软件</div>
          <div class="daily-bars">
            <div v-for="g in rankedGames" :key="g.id" class="daily-item">
              <span class="d-name">{{ g.shortTitle }}</span>
              <div class="d-track">
                <div class="d-fill" :style="{ width: barPercent(g.seconds) + '%', background: g.accent }"></div>
              </div>
              <span class="d-val">{{ formatShortClock(g.seconds) }}</span>
            </div>
          </div>
        </div>

        <div v-else class="al-lib-top">
          <div class="lib-detail" v-if="focusedGame">
            <img :src="focusedGame.cover" class="lib-thumb" alt="" />
            <div class="lib-meta">
              <div class="lib-name">{{ focusedGame.title }}</div>
              <div class="lib-stats">
                <div><span>累计时长</span><b>{{ formatDuration(gameStat(focusedGame.id).totalSeconds) }}</b></div>
                <div><span>启动次数</span><b>{{ gameStat(focusedGame.id).launches }} 次</b></div>
                <div><span>最近记录</span><b>{{ gameStat(focusedGame.id).lastPlayed || '-' }}</b></div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </template>

    <template v-else>
      <div class="al-bot">
        <div v-if="mode === 'home'" class="al-home-buttons">
          <button class="al-big-btn" @click="switchMode('daily')">
            <span class="ic">📊</span>
            <div>
              <strong>每天的记录</strong>
              <small>查看游玩柱状图与排行</small>
            </div>
          </button>
          <button class="al-big-btn" @click="switchMode('library')">
            <span class="ic">📘</span>
            <div>
              <strong>软件图鉴</strong>
              <small>翻页查看已收录的 6 款卡带</small>
            </div>
          </button>
        </div>

        <div v-else-if="mode === 'daily'" class="al-rank-list">
          <div class="rank-head">累计时长排行榜</div>
          <div class="rank-scroll">
            <div v-for="(g, i) in rankedGames" :key="g.id" class="rank-row">
              <span class="medal">{{ i === 0 ? '🥇' : i === 1 ? '🥈' : i === 2 ? '🥉' : i + 1 }}</span>
              <img :src="g.cover" class="rank-ic" alt="" />
              <span class="rank-title">{{ g.shortTitle }}</span>
              <span class="rank-time">{{ formatShortClock(g.seconds) }}</span>
            </div>
          </div>
        </div>

        <div v-else class="al-book-spread">
          <div class="book-page-grid">
            <button
              v-for="g in games"
              :key="g.id"
              class="book-tile"
              :class="{ active: focusedId === g.id }"
              @click="selectBookGame(g.id)"
            >
              <img :src="g.cover" :alt="g.shortTitle" />
            </button>
          </div>
          <div class="book-footer-hint">点击图鉴图标查看详细游玩记录</div>
        </div>

        <div class="al-bot-bar">
          <button class="al-nav-btn" @click="handleBack">↩ {{ mode === 'home' ? '返回主菜单' : '返回' }}</button>
          <button v-if="mode === 'library' && focusedGame" class="al-nav-btn primary" @click="$emit('launch', focusedGame)">
            ▶ 启动此卡带
          </button>
        </div>
      </div>
    </template>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { formatDuration, formatShortClock } from '../utils/activityStore.js'
import { soundEngine } from '../audio/soundEngine.js'

const props = defineProps({
  screen: { type: String, required: true }, // 'top' | 'bottom'
  games: { type: Array, required: true },
  state: { type: Object, required: true },
  mode: { type: String, default: 'home' },
  focusedId: { type: String, default: 'minecraft' },
})

const emit = defineEmits(['update:mode', 'update:focusedId', 'close', 'launch'])

const todayLabel = computed(() => {
  const d = new Date()
  const w = ['日', '一', '二', '三', '四', '五', '六'][d.getDay()]
  return `${d.getFullYear()}年${d.getMonth() + 1}月${d.getDate()}日(${w})`
})

function gameStat(id) {
  return props.state.stats?.[id] || { totalSeconds: 0, launches: 0, lastPlayed: '-' }
}

const rankedGames = computed(() => {
  return props.games
    .map((g) => ({
      ...g,
      seconds: gameStat(g.id).totalSeconds || 0,
      launches: gameStat(g.id).launches || 0,
    }))
    .sort((a, b) => b.seconds - a.seconds)
})

const totalSeconds = computed(() => rankedGames.value.reduce((acc, g) => acc + g.seconds, 0))
const totalLaunches = computed(() => rankedGames.value.reduce((acc, g) => acc + g.launches, 0))
const maxSeconds = computed(() => Math.max(60, ...rankedGames.value.map((g) => g.seconds)))

const todayGames = computed(() => rankedGames.value.filter((g) => g.seconds > 0))
const todayTotal = computed(() => totalSeconds.value)
const focusedGame = computed(() => props.games.find((g) => g.id === props.focusedId) || props.games[0])

function barPercent(sec) {
  return Math.max(8, Math.round((sec / maxSeconds.value) * 100))
}

function tinyLabel(g) {
  const map = {
    minecraft: 'MC',
    blacksouls1: 'BS 1',
    blacksouls2: 'BS 2',
    'queens-casino': 'Casino',
    tenmao1: '魔王1',
    tenmao2: '魔王2',
  }
  return map[g.id] || g.shortTitle.slice(0, 4)
}

function switchMode(next) {
  soundEngine.playPageFlip()
  emit('update:mode', next)
}

function selectBookGame(id) {
  soundEngine.playCursor()
  emit('update:focusedId', id)
}

function handleBack() {
  soundEngine.playBack()
  if (props.mode === 'home') {
    emit('close')
  } else {
    emit('update:mode', 'home')
  }
}
</script>

<style scoped>
.applet-dual {
  width: 100%;
  height: 100%;
}

.al-top,
.al-bot {
  width: 100%;
  height: 100%;
  background:
    linear-gradient(rgba(110, 175, 145, 0.14) 1px, transparent 1px),
    linear-gradient(90deg, rgba(110, 175, 145, 0.14) 1px, transparent 1px),
    #eef8f3;
  background-size: 14px 14px;
  display: flex;
  flex-direction: column;
  color: #1f332a;
  overflow: hidden;
}

.al-header-bar {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 5px 10px;
  background: linear-gradient(180deg, #43b678, #2f9960);
  color: #ffffff;
  font-size: 11px;
  font-weight: 800;
}

.al-date {
  margin-left: auto;
  font-weight: 600;
  opacity: 0.92;
  font-size: 10px;
}

.al-summary-grid {
  flex: 1;
  display: grid;
  grid-template-columns: 1.15fr 1fr;
  gap: 8px;
  padding: 10px;
  align-items: center;
}

.al-notebook-card {
  background: rgba(255, 255, 255, 0.92);
  border: 1.5px solid #b5dec7;
  border-radius: 10px;
  padding: 8px 10px;
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.al-row {
  display: flex;
  justify-content: space-between;
  font-size: 11px;
  border-bottom: 1px dashed #d3ebde;
  padding-bottom: 3px;
}

.al-row strong {
  color: #1c7c4a;
}

.al-mini-chart {
  background: rgba(255, 255, 255, 0.9);
  border: 1.5px solid #b5dec7;
  border-radius: 10px;
  padding: 8px;
  height: 118px;
  display: flex;
  flex-direction: column;
}

.chart-caption {
  font-size: 10px;
  font-weight: 700;
  color: #3d6352;
  text-align: center;
  margin-bottom: 4px;
}

.bars-row {
  flex: 1;
  display: flex;
  align-items: flex-end;
  justify-content: space-around;
  gap: 4px;
}

.bar-col {
  display: flex;
  flex-direction: column;
  align-items: center;
  height: 100%;
  justify-content: flex-end;
  width: 24px;
}

.bar-fill {
  width: 14px;
  border-radius: 3px 3px 0 0;
  min-height: 6px;
}

.bar-col span {
  font-size: 8px;
  margin-top: 2px;
  color: #466357;
  white-space: nowrap;
}

.al-daily-top {
  flex: 1;
  padding: 8px 12px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.daily-banner {
  background: #d86d57;
  color: #fff;
  font-size: 11px;
  font-weight: 700;
  text-align: center;
  padding: 3px 8px;
  border-radius: 6px;
}

.daily-bars {
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.daily-item {
  display: grid;
  grid-template-columns: 78px 1fr 38px;
  align-items: center;
  gap: 6px;
  font-size: 10px;
}

.d-name {
  font-weight: 700;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.d-track {
  height: 10px;
  background: #d7eadd;
  border-radius: 999px;
  overflow: hidden;
}

.d-fill {
  height: 100%;
  border-radius: 999px;
}

.d-val {
  text-align: right;
  font-family: monospace;
  font-weight: 700;
}

.al-lib-top {
  flex: 1;
  padding: 12px;
  display: flex;
  align-items: center;
}

.lib-detail {
  width: 100%;
  background: rgba(255, 255, 255, 0.94);
  border: 2px solid #9fd4b8;
  border-radius: 12px;
  padding: 10px;
  display: flex;
  gap: 12px;
  align-items: center;
}

.lib-thumb {
  width: 72px;
  height: 72px;
  border-radius: 10px;
  object-fit: cover;
  border: 2px solid #d5e7dd;
}

.lib-meta {
  flex: 1;
}

.lib-name {
  font-size: 13px;
  font-weight: 800;
  margin-bottom: 6px;
}

.lib-stats {
  display: flex;
  flex-direction: column;
  gap: 3px;
  font-size: 11px;
}

.lib-stats div {
  display: flex;
  justify-content: space-between;
}

/* Bottom screen */
.al-home-buttons {
  flex: 1;
  padding: 16px 18px;
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 12px;
}

.al-big-btn {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px 16px;
  border-radius: 12px;
  border: 2px solid #9fd4b8;
  background: linear-gradient(180deg, #ffffff, #e9f6ef);
  box-shadow: 0 3px 0 #b8dec9;
  cursor: pointer;
  text-align: left;
  transition: transform 0.1s ease;
}

.al-big-btn:hover {
  border-color: #36b06d;
}

.al-big-btn:active {
  transform: translateY(2px);
}

.al-big-btn .ic {
  font-size: 24px;
}

.al-big-btn strong {
  display: block;
  font-size: 14px;
  color: #193b2a;
}

.al-big-btn small {
  font-size: 10px;
  color: #557a67;
}

.al-rank-list {
  flex: 1;
  display: flex;
  flex-direction: column;
  padding: 8px 12px;
  overflow: hidden;
}

.rank-head {
  font-size: 11px;
  font-weight: 800;
  color: #1d7548;
  margin-bottom: 5px;
}

.rank-scroll {
  flex: 1;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.rank-row {
  display: flex;
  align-items: center;
  gap: 8px;
  background: rgba(255, 255, 255, 0.9);
  border: 1px solid #c6e4d3;
  border-radius: 8px;
  padding: 4px 8px;
  font-size: 11px;
}

.medal {
  width: 18px;
  text-align: center;
  font-weight: 800;
}

.rank-ic {
  width: 24px;
  height: 24px;
  border-radius: 5px;
  object-fit: cover;
}

.rank-title {
  flex: 1;
  font-weight: 700;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.rank-time {
  font-family: monospace;
  font-weight: 800;
  color: #218550;
}

.al-book-spread {
  flex: 1;
  padding: 10px 14px;
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 8px;
}

.book-page-grid {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 8px;
  background: rgba(255, 255, 255, 0.9);
  border: 2px solid #96ccb0;
  border-radius: 10px;
  padding: 10px;
}

.book-tile {
  aspect-ratio: 1;
  border-radius: 10px;
  border: 2.5px solid #d5e6dc;
  overflow: hidden;
  padding: 0;
  background: #fff;
  cursor: pointer;
}

.book-tile.active {
  border-color: #12c4d9;
  box-shadow: 0 0 0 2px rgba(18, 196, 217, 0.35);
}

.book-tile img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.book-footer-hint {
  text-align: center;
  font-size: 10px;
  color: #4f7763;
}

.al-bot-bar {
  display: flex;
  gap: 6px;
  padding: 6px 10px;
  background: rgba(255, 255, 255, 0.92);
  border-top: 1px solid #bde0cd;
}

.al-nav-btn {
  flex: 1;
  border: 1.5px solid #9ecdb4;
  background: #f5fbf8;
  border-radius: 8px;
  padding: 5px 8px;
  font-size: 11px;
  font-weight: 800;
  color: #214a35;
  cursor: pointer;
}

.al-nav-btn.primary {
  background: linear-gradient(180deg, #43be79, #2da160);
  color: #fff;
  border-color: #278f54;
}
</style>
