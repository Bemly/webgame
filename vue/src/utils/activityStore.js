/**
 * Local persistence for 3DS Activity Log (回忆记录帐), Play Coins, and Settings
 */

const STORAGE_KEY = 'n2dsll_webgame_hub_v1'

function todayKey() {
  const d = new Date()
  const y = d.getFullYear()
  const m = String(d.getMonth() + 1).padStart(2, '0')
  const day = String(d.getDate()).padStart(2, '0')
  return `${y}-${m}-${day}`
}

function defaultState() {
  const today = todayKey()
  return {
    playCoins: 42,
    theme: 'creeper', // 'classic' | 'creeper' | 'dark'
    gridRows: 2,      // 1 | 2 | 3
    sfxVolume: 0.72,
    bgmVolume: 0.24,
    bgmEnabled: false,
    insertedGameId: 'minecraft',
    customUrls: {},
    stats: {
      minecraft: { totalSeconds: 1840, launches: 5, firstPlayed: today, lastPlayed: today },
      blacksouls1: { totalSeconds: 920, launches: 2, firstPlayed: today, lastPlayed: today },
      blacksouls2: { totalSeconds: 610, launches: 1, firstPlayed: today, lastPlayed: today },
      'queens-casino': { totalSeconds: 480, launches: 3, firstPlayed: today, lastPlayed: today },
      tenmao1: { totalSeconds: 730, launches: 2, firstPlayed: today, lastPlayed: today },
      tenmao2: { totalSeconds: 310, launches: 1, firstPlayed: today, lastPlayed: today },
    },
    daily: {
      [today]: {
        minecraft: 1840,
        blacksouls1: 920,
        'queens-casino': 480,
      },
    },
  }
}

export function loadHubState() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return defaultState()
    const parsed = JSON.parse(raw)
    return {
      ...defaultState(),
      ...parsed,
      stats: { ...defaultState().stats, ...(parsed.stats || {}) },
      daily: { ...defaultState().daily, ...(parsed.daily || {}) },
      customUrls: { ...(parsed.customUrls || {}) },
    }
  } catch {
    return defaultState()
  }
}

export function saveHubState(state) {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(state))
  } catch {
    // ignore quota errors
  }
}

export function recordGameLaunch(state, gameId) {
  const today = todayKey()
  if (!state.stats[gameId]) {
    state.stats[gameId] = { totalSeconds: 0, launches: 0, firstPlayed: today, lastPlayed: today }
  }
  state.stats[gameId].launches += 1
  state.stats[gameId].lastPlayed = today
  state.playCoins = Math.min(300, (state.playCoins || 0) + 1)
  if (!state.daily[today]) state.daily[today] = {}
  if (!state.daily[today][gameId]) state.daily[today][gameId] = 0
  saveHubState(state)
}

export function addPlaySeconds(state, gameId, seconds) {
  if (!seconds || seconds <= 0) return
  const today = todayKey()
  if (!state.stats[gameId]) {
    state.stats[gameId] = { totalSeconds: 0, launches: 1, firstPlayed: today, lastPlayed: today }
  }
  state.stats[gameId].totalSeconds += Math.round(seconds)
  state.stats[gameId].lastPlayed = today
  if (!state.daily[today]) state.daily[today] = {}
  state.daily[today][gameId] = (state.daily[today][gameId] || 0) + Math.round(seconds)
  saveHubState(state)
}

export function formatDuration(seconds) {
  const s = Math.max(0, Math.floor(seconds || 0))
  const h = Math.floor(s / 3600)
  const m = Math.floor((s % 3600) / 60)
  if (h > 0) return `${h}小时 ${m}分`
  if (m > 0) return `${m}分 ${s % 60}秒`
  return `${s}秒`
}

export function formatShortClock(seconds) {
  const s = Math.max(0, Math.floor(seconds || 0))
  const h = Math.floor(s / 3600)
  const m = Math.floor((s % 3600) / 60)
  return `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}`
}
