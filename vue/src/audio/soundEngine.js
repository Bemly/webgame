/**
 * Authentic Nintendo 3DS / New 2DS LL Sound Engine
 * Uses open-source TWiLightMenu++ 3dsmenu authentic 3DS sounds (public/sfx/*.wav + menu.mp3)
 * with zero-latency preloaded Web Audio buffers + crisp synthesized mechanical cartridge Foley.
 */

class SoundEngine {
  constructor() {
    this.ctx = null
    this.masterGain = null
    this.sfxVolume = 0.78
    this.bgmVolume = 0.28
    this.muted = false
    this.bgmPlaying = false
    this.bgmAudio = null
    this.buffers = new Map()
    this.manifest = null
    this.preloadPromise = null
  }

  ensureContext() {
    if (!this.ctx) {
      const AC = window.AudioContext || window.webkitAudioContext
      if (!AC) return null
      this.ctx = new AC()
      this.masterGain = this.ctx.createGain()
      this.masterGain.gain.value = this.muted ? 0 : 1
      this.masterGain.connect(this.ctx.destination)
    }
    if (this.ctx.state === 'suspended') {
      this.ctx.resume().catch(() => {})
    }
    return this.ctx
  }

  preloadAll() {
    if (this.preloadPromise) return this.preloadPromise
    this.preloadPromise = fetch('./sfx/manifest.json')
      .then((r) => (r.ok ? r.json() : {}))
      .catch(() => ({}))
      .then(async (manifest) => {
        this.manifest = manifest || {}
        const entries = Object.entries(this.manifest).filter(
          ([k, v]) => !k.startsWith('_') && k !== 'bgm' && typeof v === 'string'
        )
        const ctx = this.ensureContext()
        if (!ctx) return
        // Deduplicate file fetches
        const uniqueFiles = [...new Set(entries.map(([, f]) => f))]
        const fileBufs = new Map()
        await Promise.all(
          uniqueFiles.map(async (file) => {
            try {
              const res = await fetch(`./sfx/${file}`)
              if (!res.ok) return
              const ab = await res.arrayBuffer()
              const decoded = await ctx.decodeAudioData(ab)
              fileBufs.set(file, decoded)
            } catch {
              // ignore decode errors
            }
          })
        )
        for (const [key, file] of entries) {
          if (fileBufs.has(file)) {
            this.buffers.set(key, fileBufs.get(file))
          }
        }
      })
    return this.preloadPromise
  }

  setMuted(muted) {
    this.muted = Boolean(muted)
    if (this.masterGain && this.ctx) {
      this.masterGain.gain.setTargetAtTime(this.muted ? 0 : 1, this.ctx.currentTime, 0.03)
    }
    if (this.bgmAudio) {
      this.bgmAudio.muted = this.muted
    }
  }

  _playSample(name, gainScale = 1.0) {
    if (this.muted) return true
    const buf = this.buffers.get(name)
    if (!buf) {
      // Trigger lazy preload if not started yet
      if (!this.preloadPromise) this.preloadAll()
      return false
    }
    const ctx = this.ensureContext()
    if (!ctx) return false
    const src = ctx.createBufferSource()
    const g = ctx.createGain()
    g.gain.value = this.sfxVolume * gainScale
    src.buffer = buf
    src.connect(g)
    g.connect(this.masterGain)
    src.start()
    return true
  }

  tone(freq, startOffset, duration, { type = 'sine', gain = 0.2, freqEnd = null, attack = 0.005 } = {}) {
    const ctx = this.ensureContext()
    if (!ctx || this.muted) return
    const now = ctx.currentTime + startOffset
    const osc = ctx.createOscillator()
    const g = ctx.createGain()
    osc.type = type
    osc.frequency.setValueAtTime(freq, now)
    if (freqEnd) osc.frequency.exponentialRampToValueAtTime(freqEnd, now + duration)
    const peak = Math.max(0.0001, gain * this.sfxVolume)
    g.gain.setValueAtTime(0.0001, now)
    g.gain.linearRampToValueAtTime(peak, now + attack)
    g.gain.exponentialRampToValueAtTime(0.0001, now + duration)
    osc.connect(g)
    g.connect(this.masterGain)
    osc.start(now)
    osc.stop(now + duration + 0.02)
  }

  noiseBurst(startOffset, duration, { freq = 1800, q = 2.0, gain = 0.14 } = {}) {
    const ctx = this.ensureContext()
    if (!ctx || this.muted) return
    const now = ctx.currentTime + startOffset
    const len = Math.max(1, Math.floor(ctx.sampleRate * duration))
    const buffer = ctx.createBuffer(1, len, ctx.sampleRate)
    const data = buffer.getChannelData(0)
    for (let i = 0; i < len; i++) {
      data[i] = (Math.random() * 2 - 1) * Math.exp(-i / (len * 0.35))
    }
    const src = ctx.createBufferSource()
    src.buffer = buffer
    const filter = ctx.createBiquadFilter()
    filter.type = 'bandpass'
    filter.frequency.setValueAtTime(freq, now)
    filter.Q.setValueAtTime(q, now)
    const g = ctx.createGain()
    g.gain.setValueAtTime(gain * this.sfxVolume, now)
    g.gain.exponentialRampToValueAtTime(0.0001, now + duration)
    src.connect(filter)
    filter.connect(g)
    g.connect(this.masterGain)
    src.start(now)
  }

  playCursor() {
    if (this._playSample('cursor', 0.85)) return
    this.tone(1180, 0, 0.045, { type: 'triangle', gain: 0.16, freqEnd: 1420, attack: 0.002 })
  }

  playSelect() {
    if (this._playSample('select', 1.0)) return
    this.tone(1318.5, 0, 0.09, { type: 'triangle', gain: 0.2, attack: 0.003 })
    this.tone(1975.5, 0.048, 0.15, { type: 'sine', gain: 0.2, attack: 0.004 })
  }

  playBack() {
    if (this._playSample('back', 0.9)) return
    this.tone(880, 0, 0.07, { type: 'triangle', gain: 0.16, freqEnd: 587.3, attack: 0.003 })
  }

  playZoom(zoomIn = true) {
    if (this._playSample('zoom', 0.95)) return
    this.tone(zoomIn ? 560 : 920, 0, 0.08, { type: 'sine', gain: 0.18, freqEnd: zoomIn ? 920 : 520 })
  }

  playWrong() {
    if (this._playSample('wrong', 0.9)) return
    this.tone(240, 0, 0.12, { type: 'square', gain: 0.12 })
  }

  playBoot() {
    if (this._playSample('boot', 0.95)) return
    const notes = [523.25, 659.25, 783.99, 1046.5, 1318.5]
    notes.forEach((f, idx) => {
      this.tone(f, idx * 0.055, 0.8, { type: 'sine', gain: 0.13 - idx * 0.015, attack: 0.015 })
    })
  }

  playLaunch() {
    if (this._playSample('launch', 0.95)) return
    const arp = [659.25, 880.0, 1174.66, 1567.98]
    arp.forEach((f, i) => this.tone(f, i * 0.045, 0.4, { type: 'triangle', gain: 0.18, attack: 0.006 }))
  }

  playLidToggle(opening = true) {
    if (this._playSample(opening ? 'lid_open' : 'lid_close', 0.9)) return
    this.noiseBurst(0, 0.03, { freq: opening ? 2400 : 1500, q: 3.0, gain: 0.2 })
  }

  // Tactile mechanical plastic case & cartridge Foley
  playCaseOpen() {
    this.noiseBurst(0, 0.035, { freq: 2900, q: 3.4, gain: 0.24 })
    this.tone(360, 0.005, 0.045, { type: 'triangle', gain: 0.15, freqEnd: 620, attack: 0.002 })
    this.noiseBurst(0.06, 0.05, { freq: 1400, q: 1.8, gain: 0.1 })
  }

  playCaseClose() {
    this.noiseBurst(0, 0.03, { freq: 2200, q: 2.8, gain: 0.22 })
    this.tone(520, 0, 0.04, { type: 'triangle', gain: 0.16, freqEnd: 240, attack: 0.002 })
  }

  playCartPop() {
    this.noiseBurst(0, 0.028, { freq: 3400, q: 4.0, gain: 0.22 })
    this.tone(480, 0, 0.055, { type: 'sine', gain: 0.17, freqEnd: 980, attack: 0.002 })
  }

  playCartInsert() {
    this.noiseBurst(0, 0.09, { freq: 1600, q: 1.6, gain: 0.12 })
    this.noiseBurst(0.11, 0.024, { freq: 4100, q: 4.5, gain: 0.3 })
    this.tone(240, 0.11, 0.035, { type: 'square', gain: 0.11, freqEnd: 140, attack: 0.001 })
    this.noiseBurst(0.16, 0.022, { freq: 4800, q: 5.0, gain: 0.26 })
    setTimeout(() => this._playSample('select', 0.9), 260)
  }

  playCartEject() {
    this.noiseBurst(0, 0.022, { freq: 3800, q: 4.5, gain: 0.25 })
    this.tone(620, 0.05, 0.075, { type: 'triangle', gain: 0.16, freqEnd: 320, attack: 0.002 })
    this.noiseBurst(0.06, 0.06, { freq: 1800, q: 2.0, gain: 0.14 })
  }

  playPageFlip() {
    if (this._playSample('zoom', 0.75)) return
    this.noiseBurst(0, 0.065, { freq: 2600, q: 1.4, gain: 0.14 })
  }

  playBlow() {
    this.noiseBurst(0, 0.22, { freq: 900, q: 0.9, gain: 0.14 })
  }

  startBgm() {
    if (this.bgmPlaying) return
    this.bgmPlaying = true
    if (!this.bgmAudio) {
      this.bgmAudio = new Audio('./sfx/menu.mp3')
      this.bgmAudio.loop = true
      this.bgmAudio.volume = this.bgmVolume
      this.bgmAudio.muted = this.muted
    }
    this.bgmAudio.play().catch(() => {
      this.bgmPlaying = false
    })
  }

  stopBgm() {
    this.bgmPlaying = false
    if (this.bgmAudio) {
      this.bgmAudio.pause()
      this.bgmAudio.currentTime = 0
    }
  }

  toggleBgm() {
    if (this.bgmPlaying) {
      this.stopBgm()
      return false
    }
    this.startBgm()
    return true
  }
}

export const soundEngine = new SoundEngine()
