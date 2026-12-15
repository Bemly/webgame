import * as THREE from 'three'

const coverImageCache = new Map()

function loadImage(src) {
  if (coverImageCache.has(src)) return coverImageCache.get(src)
  const p = new Promise((resolve) => {
    const img = new Image()
    img.crossOrigin = 'anonymous'
    img.onload = () => resolve(img)
    img.onerror = () => resolve(null)
    img.src = src
  })
  coverImageCache.set(src, p)
  return p
}

/**
 * Generates the authentic New Nintendo 2DS LL Minecraft Creeper Edition
 * outer lid pixel-mosaic texture + matching bump/height map.
 * Matches the real 8x12 blocky lime-green pixel mosaic & black Creeper face.
 */
export function createCreeperLidTextures() {
  const w = 1024
  const h = 640
  const colorCanvas = document.createElement('canvas')
  colorCanvas.width = w
  colorCanvas.height = h
  const ctx = colorCanvas.getContext('2d')

  const bumpCanvas = document.createElement('canvas')
  bumpCanvas.width = w
  bumpCanvas.height = h
  const bctx = bumpCanvas.getContext('2d')

  // Base lime green matching the official Creeper Edition shell
  ctx.fillStyle = '#79be3f'
  ctx.fillRect(0, 0, w, h)
  bctx.fillStyle = '#808080'
  bctx.fillRect(0, 0, w, h)

  const cols = 16
  const rows = 10
  const cellW = w / cols
  const cellH = h / rows

  // Authentic Minecraft Creeper greens palette
  const greens = [
    '#66ad32', '#73ba3b', '#81c848', '#5fa42d',
    '#89ce50', '#6cb436', '#7ac041', '#589b28',
  ]

  // Deterministic pseudo-random for pixel mosaic
  const hash = (x, y) => {
    const n = Math.sin(x * 127.1 + y * 311.7) * 43758.5453
    return n - Math.floor(n)
  }

  // Creeper face grid centered on the lid (8x8 region in columns 4..11, rows 1..8)
  const isFaceBlack = (c, r) => {
    const fc = c - 4
    const fr = r - 1
    if (fc < 0 || fc > 7 || fr < 0 || fr > 7) return false
    // Left eye (2x2)
    if (fc >= 1 && fc <= 2 && fr >= 1 && fr <= 2) return true
    // Right eye (2x2)
    if (fc >= 5 && fc <= 6 && fr >= 1 && fr <= 2) return true
    // Nose / upper mouth (2x1)
    if (fc >= 3 && fc <= 4 && fr === 3) return true
    // Middle mouth (4x2)
    if (fc >= 2 && fc <= 5 && (fr === 4 || fr === 5)) return true
    // Lower fangs (1x1 on each side)
    if ((fc === 2 || fc === 5) && fr === 6) return true
    return false
  }

  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      const x = c * cellW
      const y = r * cellH
      const black = isFaceBlack(c, r)
      const hVal = hash(c, r)

      if (black) {
        // Matte charcoal-black recessed Creeper facial blocks
        ctx.fillStyle = hVal > 0.5 ? '#1b1d1b' : '#212420'
        ctx.fillRect(x, y, cellW, cellH)
        // Subtle inner bevel highlight
        ctx.strokeStyle = 'rgba(255,255,255,0.05)'
        ctx.lineWidth = 2
        ctx.strokeRect(x + 2, y + 2, cellW - 4, cellH - 4)

        // Recessed in bump map
        bctx.fillStyle = '#2a2a2a'
        bctx.fillRect(x + 2, y + 2, cellW - 4, cellH - 4)
      } else {
        const shade = greens[Math.floor(hVal * greens.length)]
        ctx.fillStyle = shade
        ctx.fillRect(x, y, cellW, cellH)

        // Tactile raised block bevel lines (signature N2DSLL Creeper Edition embossed texture!)
        ctx.fillStyle = 'rgba(255,255,255,0.12)'
        ctx.fillRect(x, y, cellW, 3)
        ctx.fillRect(x, y, 3, cellH)
        ctx.fillStyle = 'rgba(20,55,10,0.14)'
        ctx.fillRect(x, y + cellH - 3, cellW, 3)
        ctx.fillRect(x + cellW - 3, y, 3, cellH)

        // Raised pixel height variation in bump map
        const bLevel = 160 + Math.floor(hVal * 65)
        bctx.fillStyle = `rgb(${bLevel},${bLevel},${bLevel})`
        bctx.fillRect(x + 3, y + 3, cellW - 6, cellH - 6)
        bctx.strokeStyle = '#555555'
        bctx.lineWidth = 3
        bctx.strokeRect(x + 1.5, y + 1.5, cellW - 3, cellH - 3)
      }
    }
  }

  // Glossy black outer camera bar near top edge of lid (signature New 2DS LL detail)
  ctx.fillStyle = '#141715'
  ctx.fillRect(0, 0, w, 58)
  ctx.fillStyle = 'rgba(255,255,255,0.14)'
  ctx.fillRect(0, 56, w, 3)
  bctx.fillStyle = '#d8d8d8'
  bctx.fillRect(0, 0, w, 58)

  // Subtle Nintendo debossed mark at bottom center
  ctx.fillStyle = 'rgba(25, 65, 12, 0.45)'
  ctx.font = '700 22px "M PLUS Rounded 1c", sans-serif'
  ctx.textAlign = 'center'
  ctx.fillText('Nintendo', w / 2, h - 18)

  const colorTex = new THREE.CanvasTexture(colorCanvas)
  colorTex.colorSpace = THREE.SRGBColorSpace
  colorTex.anisotropy = 8

  const bumpTex = new THREE.CanvasTexture(bumpCanvas)
  bumpTex.anisotropy = 8

  return { colorTex, bumpTex }
}

/**
 * Generates the cozy warm studio cutting-mat texture inspired by 3ds.mp4
 */
export function createCuttingMatTexture() {
  const size = 1024
  const canvas = document.createElement('canvas')
  canvas.width = size
  canvas.height = size
  const ctx = canvas.getContext('2d')

  // Warm drafting desk beige/sand mat color (like the video!)
  const grad = ctx.createRadialGradient(size / 2, size / 2, 60, size / 2, size / 2, size * 0.72)
  grad.addColorStop(0, '#ddd0b8')
  grad.addColorStop(1, '#c5b496')
  ctx.fillStyle = grad
  ctx.fillRect(0, 0, size, size)

  // Subtle paper/mat grain
  ctx.fillStyle = 'rgba(110, 90, 62, 0.03)'
  for (let i = 0; i < 4500; i++) {
    ctx.fillRect((i * 73) % size, (i * 197) % size, 2, 2)
  }

  const step = 32
  for (let i = 0; i <= size; i += step) {
    const major = i % (step * 4) === 0
    ctx.strokeStyle = major ? 'rgba(92, 76, 54, 0.28)' : 'rgba(92, 76, 54, 0.12)'
    ctx.lineWidth = major ? 1.8 : 1
    ctx.beginPath()
    ctx.moveTo(i, 0)
    ctx.lineTo(i, size)
    ctx.stroke()
    ctx.beginPath()
    ctx.moveTo(0, i)
    ctx.lineTo(size, i)
    ctx.stroke()
  }

  // Ruler numbers along bottom/left edges
  ctx.fillStyle = 'rgba(84, 68, 48, 0.42)'
  ctx.font = '600 13px monospace'
  for (let n = 1; n < 32; n++) {
    ctx.fillText(String(n), n * step - 6, size - 10)
    ctx.fillText(String(n), 8, n * step + 4)
  }

  const tex = new THREE.CanvasTexture(canvas)
  tex.colorSpace = THREE.SRGBColorSpace
  tex.wrapS = THREE.RepeatWrapping
  tex.wrapT = THREE.RepeatWrapping
  tex.repeat.set(2.2, 2.2)
  tex.anisotropy = 8
  return tex
}

function drawNew3dsHeaderLogo(ctx, x, y, scale = 1) {
  ctx.save()
  ctx.translate(x, y)
  ctx.scale(scale, scale)

  // Colorful sunburst ticks around "new"
  const dotColors = ['#e84c3d', '#f39c12', '#f1c40f', '#2ecc71', '#3498db', '#9b59b6']
  for (let i = 0; i < 6; i++) {
    const side = i < 3 ? -1 : 1
    const idx = i % 3
    const angle = (idx - 1) * 0.42
    ctx.save()
    ctx.translate(side < 0 ? 12 : 104, 24)
    ctx.rotate(angle)
    ctx.fillStyle = dotColors[i]
    ctx.fillRect(side < 0 ? -12 : 2, -2.5, 10, 5)
    ctx.restore()
  }

  ctx.fillStyle = '#1d2228'
  ctx.font = '800 32px "M PLUS Rounded 1c", sans-serif'
  ctx.fillText('new', 22, 34)

  ctx.font = '700 22px "Noto Sans SC", sans-serif'
  ctx.fillStyle = '#2a3038'
  ctx.fillText('NINTENDO', 22, 62)

  // Dual screen mini icon
  ctx.strokeStyle = '#6f7782'
  ctx.lineWidth = 2.4
  ctx.strokeRect(142, 42, 13, 10)
  ctx.strokeRect(142, 55, 13, 10)

  ctx.fillStyle = '#c81c28'
  ctx.font = '900 34px "M PLUS Rounded 1c", sans-serif'
  ctx.fillText('3', 162, 66)

  ctx.fillStyle = '#1a1e24'
  ctx.fillText('DS', 184, 66)
  ctx.font = '700 10px sans-serif'
  ctx.fillText('TM', 234, 66)
  ctx.restore()
}

/**
 * Generates an official-style square New Nintendo 3DS game case front cover texture
 * matching uploaded photo #4.
 */
export async function createBoxCoverTexture(game) {
  const w = 768
  const h = 768
  const canvas = document.createElement('canvas')
  canvas.width = w
  canvas.height = h
  const ctx = canvas.getContext('2d')

  // Full background
  ctx.fillStyle = '#15181e'
  ctx.fillRect(0, 0, w, h)

  // Artwork area below top white header
  const headerH = 128
  const img = await loadImage(game.cover)
  if (img) {
    const artH = h - headerH
    ctx.drawImage(img, 0, headerH, w, artH)
  } else {
    const g = ctx.createLinearGradient(0, headerH, w, h)
    g.addColorStop(0, game.accent || '#4b8f29')
    g.addColorStop(1, '#11161f')
    ctx.fillStyle = g
    ctx.fillRect(0, headerH, w, h - headerH)
  }

  // Subtle top/bottom vignette on art for title readability
  const vigTop = ctx.createLinearGradient(0, headerH, 0, headerH + 170)
  vigTop.addColorStop(0, 'rgba(0,0,0,0.42)')
  vigTop.addColorStop(1, 'rgba(0,0,0,0)')
  ctx.fillStyle = vigTop
  ctx.fillRect(0, headerH, w, 170)

  const vigBot = ctx.createLinearGradient(0, h - 180, 0, h)
  vigBot.addColorStop(0, 'rgba(0,0,0,0)')
  vigBot.addColorStop(1, 'rgba(0,0,0,0.72)')
  ctx.fillStyle = vigBot
  ctx.fillRect(0, h - 180, w, 180)

  // Official White New Nintendo 3DS Header Banner
  const headerGrad = ctx.createLinearGradient(0, 0, 0, headerH)
  headerGrad.addColorStop(0, '#ffffff')
  headerGrad.addColorStop(1, '#eef1f5')
  ctx.fillStyle = headerGrad
  ctx.fillRect(0, 0, w, headerH)

  // Subtle bottom edge shadow of white header
  ctx.fillStyle = 'rgba(0,0,0,0.16)'
  ctx.fillRect(0, headerH - 3, w, 3)

  // Red "ONLY FOR" arrow pill
  ctx.fillStyle = '#d93829'
  ctx.beginPath()
  ctx.roundRect(42, 26, 118, 62, 10)
  ctx.fill()
  ctx.fillStyle = '#ffffff'
  ctx.font = '900 19px sans-serif'
  ctx.textAlign = 'center'
  ctx.fillText('ONLY', 101, 52)
  ctx.fillText('FOR', 101, 74)
  ctx.textAlign = 'left'

  // new NINTENDO 3DS logo
  drawNew3dsHeaderLogo(ctx, 182, 20, 1.32)

  // Game title stylized banner across upper-middle or bottom
  ctx.save()
  ctx.textAlign = 'center'
  ctx.shadowColor = 'rgba(0,0,0,0.85)'
  ctx.shadowBlur = 14
  ctx.shadowOffsetY = 4
  ctx.fillStyle = '#ffffff'
  const titleFontSize = game.shortTitle.length > 12 ? 46 : 56
  ctx.font = `900 ${titleFontSize}px "Noto Sans SC", "M PLUS Rounded 1c", sans-serif`
  ctx.strokeStyle = 'rgba(15,18,24,0.88)'
  ctx.lineWidth = 8
  ctx.strokeText(game.shortTitle, w / 2, headerH + 84)
  ctx.fillText(game.shortTitle, w / 2, headerH + 84)

  ctx.font = '700 20px "Noto Sans SC", sans-serif'
  ctx.fillStyle = '#f2f5fa'
  ctx.fillText(game.subtitle, w / 2, headerH + 120)
  ctx.restore()

  // Rating badge bottom-left (like ESRB/CERO)
  ctx.fillStyle = '#ffffff'
  ctx.fillRect(28, h - 134, 82, 106)
  ctx.strokeStyle = '#111111'
  ctx.lineWidth = 4
  ctx.strokeRect(28, h - 134, 82, 106)
  ctx.fillStyle = '#111111'
  ctx.fillRect(28, h - 134, 82, 26)
  ctx.fillStyle = '#ffffff'
  ctx.font = '800 13px sans-serif'
  ctx.textAlign = 'center'
  ctx.fillText('WEBGAME', 69, h - 116)
  ctx.fillStyle = '#111111'
  ctx.font = '900 22px sans-serif'
  ctx.fillText(game.rating || 'ALL', 69, h - 68)
  ctx.font = '700 11px sans-serif'
  ctx.fillText('N2DSLL HUB', 69, h - 38)

  // Official-style bottom 2D strip
  ctx.fillStyle = 'rgba(255,255,255,0.92)'
  ctx.beginPath()
  ctx.roundRect(130, h - 64, w - 160, 34, 6)
  ctx.fill()
  ctx.fillStyle = '#222831'
  ctx.font = '700 16px "Noto Sans SC", sans-serif'
  ctx.textAlign = 'center'
  ctx.fillText(`Plays on New Nintendo 2DS LL Web · ${game.size}`, 130 + (w - 160) / 2, h - 41)

  const tex = new THREE.CanvasTexture(canvas)
  tex.colorSpace = THREE.SRGBColorSpace
  tex.anisotropy = 8
  return tex
}

/**
 * Generates an authentic Nintendo 3DS Cartridge Sticker Label texture
 * matching uploaded photos #5, #6, #7!
 */
export async function createCartridgeLabelTexture(game) {
  const w = 512
  const h = 512
  const canvas = document.createElement('canvas')
  canvas.width = w
  canvas.height = h
  const ctx = canvas.getContext('2d')

  // Rounded sticker white base
  ctx.fillStyle = '#f4f6f8'
  ctx.fillRect(0, 0, w, h)

  // Header strip
  const topH = 126
  ctx.fillStyle = '#f8f9fb'
  ctx.fillRect(0, 0, w, topH)
  drawNew3dsHeaderLogo(ctx, 36, 22, 1.48)

  // Game artwork band in center
  const botH = 68
  const artH = h - topH - botH
  const img = await loadImage(game.cover)
  if (img) {
    ctx.drawImage(img, 0, topH, w, artH)
  } else {
    ctx.fillStyle = game.accent || '#58b032'
    ctx.fillRect(0, topH, w, artH)
  }

  // Dark gradient band for legible title on cartridge label
  const g = ctx.createLinearGradient(0, topH + artH * 0.25, 0, topH + artH)
  g.addColorStop(0, 'rgba(0,0,0,0.08)')
  g.addColorStop(0.55, 'rgba(0,0,0,0.58)')
  g.addColorStop(1, 'rgba(0,0,0,0.78)')
  ctx.fillStyle = g
  ctx.fillRect(0, topH, w, artH)

  ctx.textAlign = 'center'
  ctx.font = `900 ${game.shortTitle.length > 10 ? 36 : 44}px "Noto Sans SC", "M PLUS Rounded 1c", sans-serif`
  ctx.strokeStyle = 'rgba(0,0,0,0.92)'
  ctx.lineWidth = 7
  ctx.strokeText(game.shortTitle, w / 2, topH + artH * 0.56)
  ctx.fillStyle = '#ffffff'
  ctx.fillText(game.shortTitle, w / 2, topH + artH * 0.56)

  // Golden Official Nintendo-style Seal oval
  ctx.save()
  ctx.translate(w - 76, topH + artH - 46)
  ctx.fillStyle = '#d4af37'
  ctx.beginPath()
  ctx.ellipse(0, 0, 44, 28, 0, 0, Math.PI * 2)
  ctx.fill()
  ctx.strokeStyle = '#fff1b5'
  ctx.lineWidth = 3
  ctx.stroke()
  ctx.fillStyle = '#5c4108'
  ctx.font = '800 11px sans-serif'
  ctx.fillText('OFFICIAL', 0, -2)
  ctx.fillText('WEBGAME', 0, 12)
  ctx.restore()

  // Mini rating box bottom-left of art
  ctx.fillStyle = '#ffffff'
  ctx.fillRect(20, topH + artH - 86, 54, 72)
  ctx.strokeStyle = '#111'
  ctx.lineWidth = 3
  ctx.strokeRect(20, topH + artH - 86, 54, 72)
  ctx.fillStyle = '#111'
  ctx.font = '900 16px sans-serif'
  ctx.fillText(game.rating?.slice(0, 4) || 'ALL', 47, topH + artH - 42)

  // Bottom white product code strip
  ctx.fillStyle = '#eff2f5'
  ctx.fillRect(0, h - botH, w, botH)
  ctx.fillStyle = '#1f262e'
  ctx.font = '700 26px monospace'
  ctx.textAlign = 'center'
  ctx.fillText(game.cartCode || 'LNA-CTR-WEB-JPN', w / 2, h - 24)

  const tex = new THREE.CanvasTexture(canvas)
  tex.colorSpace = THREE.SRGBColorSpace
  tex.anisotropy = 8
  return tex
}

/**
 * Generates the spine texture for the translucent 3DS game case
 */
export function createBoxSpineTexture(game) {
  const w = 128
  const h = 768
  const canvas = document.createElement('canvas')
  canvas.width = w
  canvas.height = h
  const ctx = canvas.getContext('2d')

  ctx.fillStyle = '#f5f7fa'
  ctx.fillRect(0, 0, w, h)

  // Accent bar at top
  ctx.fillStyle = game.accent || '#58b032'
  ctx.fillRect(0, 0, w, 64)

  // Vertical title text
  ctx.save()
  ctx.translate(w / 2, h / 2)
  ctx.rotate(Math.PI / 2)
  ctx.fillStyle = '#1d2228'
  ctx.font = '800 34px "Noto Sans SC", sans-serif'
  ctx.textAlign = 'center'
  ctx.textBaseline = 'middle'
  ctx.fillText(game.shortTitle, 0, 0)
  ctx.restore()

  // Bottom 3DS badge
  ctx.fillStyle = '#c81c28'
  ctx.font = '900 24px sans-serif'
  ctx.textAlign = 'center'
  ctx.fillText('3DS', w / 2, h - 42)

  const tex = new THREE.CanvasTexture(canvas)
  tex.colorSpace = THREE.SRGBColorSpace
  return tex
}

/**
 * Generates crisp embossed button cap texture (A / B / X / Y / HOME / START / SELECT)
 */
export function createButtonCapTexture(letter, { bg = '#25282c', fg = '#aeb8c4', ring = false } = {}) {
  const s = 128
  const canvas = document.createElement('canvas')
  canvas.width = s
  canvas.height = s
  const ctx = canvas.getContext('2d')

  const g = ctx.createRadialGradient(s * 0.38, s * 0.34, 6, s * 0.5, s * 0.5, s * 0.52)
  g.addColorStop(0, bg === '#25282c' ? '#3a3f46' : '#8fd452')
  g.addColorStop(1, bg)
  ctx.fillStyle = g
  ctx.fillRect(0, 0, s, s)

  if (ring) {
    ctx.strokeStyle = 'rgba(30, 66, 12, 0.38)'
    ctx.lineWidth = 6
    ctx.beginPath()
    ctx.arc(s / 2, s / 2, s * 0.44, 0, Math.PI * 2)
    ctx.stroke()
  }

  if (letter === 'HOME') {
    ctx.strokeStyle = fg
    ctx.lineWidth = 7
    ctx.lineJoin = 'round'
    ctx.lineCap = 'round'
    ctx.beginPath()
    ctx.moveTo(34, 64)
    ctx.lineTo(64, 38)
    ctx.lineTo(94, 64)
    ctx.stroke()
    ctx.beginPath()
    ctx.moveTo(44, 60)
    ctx.lineTo(44, 90)
    ctx.lineTo(84, 90)
    ctx.lineTo(84, 60)
    ctx.stroke()
  } else {
    ctx.fillStyle = fg
    ctx.font = '800 58px "M PLUS Rounded 1c", sans-serif'
    ctx.textAlign = 'center'
    ctx.textBaseline = 'middle'
    ctx.fillText(letter, s / 2, s / 2 + 3)
  }

  const tex = new THREE.CanvasTexture(canvas)
  tex.colorSpace = THREE.SRGBColorSpace
  tex.anisotropy = 4
  return tex
}

/**
 * Generates crisp embossed printed label decal for lower shell (START, SELECT, MIC)
 */
export function createShellTextTexture(text, color = '#335916') {
  const canvas = document.createElement('canvas')
  canvas.width = 256
  canvas.height = 64
  const ctx = canvas.getContext('2d')
  ctx.clearRect(0, 0, 256, 64)
  ctx.fillStyle = color
  ctx.font = '800 34px "M PLUS Rounded 1c", sans-serif'
  ctx.textAlign = 'left'
  ctx.textBaseline = 'middle'
  ctx.fillText(text, 8, 34)
  const tex = new THREE.CanvasTexture(canvas)
  tex.colorSpace = THREE.SRGBColorSpace
  return tex
}

/**
 * Generates live preview textures for the 3D console's upper and lower screens
 * when viewing the console on the 3D desk.
 */
export function createConsoleScreenCanvas(width, height) {
  const canvas = document.createElement('canvas')
  canvas.width = width
  canvas.height = height
  const ctx = canvas.getContext('2d')
  const tex = new THREE.CanvasTexture(canvas)
  tex.colorSpace = THREE.SRGBColorSpace
  tex.minFilter = THREE.LinearFilter
  tex.magFilter = THREE.LinearFilter
  return { canvas, ctx, tex }
}

export async function paintConsoleTopScreen(screenObj, game, insertedGame) {
  const { canvas, ctx, tex } = screenObj
  const w = canvas.width
  const h = canvas.height

  // Soft 3DS top screen sky gradient
  const grad = ctx.createLinearGradient(0, 0, 0, h)
  grad.addColorStop(0, '#dff1fb')
  grad.addColorStop(0.55, '#eef8fe')
  grad.addColorStop(1, '#cde6f6')
  ctx.fillStyle = grad
  ctx.fillRect(0, 0, w, h)

  // Subtle horizontal scan/grid lines
  ctx.fillStyle = 'rgba(120, 165, 200, 0.08)'
  for (let y = 0; y < h; y += 8) {
    ctx.fillRect(0, y, w, 2)
  }

  // Top Status Bar
  ctx.fillStyle = 'rgba(255,255,255,0.78)'
  ctx.fillRect(0, 0, w, 34)
  ctx.fillStyle = '#2a8f46'
  ctx.font = '700 15px "Noto Sans SC", sans-serif'
  ctx.textAlign = 'left'
  ctx.fillText('● 无线 ON', 14, 22)
  ctx.fillStyle = '#334155'
  ctx.textAlign = 'right'
  const now = new Date()
  const tStr = `${now.getMonth() + 1}/${now.getDate()}  ${String(now.getHours()).padStart(2, '0')}:${String(now.getMinutes()).padStart(2, '0')}`
  ctx.fillText(tStr, w - 16, 22)

  // Center floating game emblem card
  const active = game || insertedGame
  if (active) {
    const img = active.cover ? await loadImage(active.cover) : null
    ctx.save()
    ctx.shadowColor = 'rgba(15, 35, 60, 0.28)'
    ctx.shadowBlur = 18
    ctx.shadowOffsetY = 8
    ctx.fillStyle = '#ffffff'
    ctx.beginPath()
    ctx.roundRect(w / 2 - 102, 54, 204, 152, 16)
    ctx.fill()
    ctx.restore()

    if (img) {
      ctx.save()
      ctx.beginPath()
      ctx.roundRect(w / 2 - 96, 60, 192, 140, 12)
      ctx.clip()
      ctx.drawImage(img, w / 2 - 96, 60, 192, 140)
      ctx.restore()
    } else {
      ctx.fillStyle = active.accent || '#58b032'
      ctx.beginPath()
      ctx.roundRect(w / 2 - 96, 60, 192, 140, 12)
      ctx.fill()
    }

    ctx.fillStyle = '#1e293b'
    ctx.font = '800 22px "Noto Sans SC", sans-serif'
    ctx.textAlign = 'center'
    ctx.fillText(active.shortTitle, w / 2, 238)
    ctx.fillStyle = '#526275'
    ctx.font = '500 14px "Noto Sans SC", sans-serif'
    ctx.fillText(active.subtitle || '', w / 2, 260)
  }

  tex.needsUpdate = true
}

export async function paintConsoleBottomScreen(screenObj, games, selectedId, insertedId) {
  const { canvas, ctx, tex } = screenObj
  const w = canvas.width
  const h = canvas.height

  // Classic 3DS bottom background
  const grad = ctx.createLinearGradient(0, 0, 0, h)
  grad.addColorStop(0, '#eef7fd')
  grad.addColorStop(1, '#d8ebf7')
  ctx.fillStyle = grad
  ctx.fillRect(0, 0, w, h)

  // Grid dots
  ctx.fillStyle = 'rgba(100, 145, 185, 0.16)'
  for (let y = 40; y < h - 40; y += 20) {
    for (let x = 20; x < w; x += 20) {
      ctx.fillRect(x, y, 2, 2)
    }
  }

  // Title bubble
  const active = games.find((g) => g.id === selectedId) || games[0]
  ctx.fillStyle = 'rgba(255,255,255,0.92)'
  ctx.beginPath()
  ctx.roundRect(28, 36, w - 56, 52, 12)
  ctx.fill()
  ctx.strokeStyle = '#c2d8ea'
  ctx.lineWidth = 2
  ctx.stroke()

  ctx.fillStyle = '#1e293b'
  ctx.font = '700 18px "Noto Sans SC", sans-serif'
  ctx.textAlign = 'center'
  ctx.fillText(active ? active.title : 'New Nintendo 2DS LL', w / 2, 68)

  // Icon grid (2 rows x 4 cols)
  const cols = 4
  const tile = 68
  const gap = 16
  const startX = (w - (cols * tile + (cols - 1) * gap)) / 2
  const startY = 104

  for (let i = 0; i < Math.min(8, games.length); i++) {
    const g = games[i]
    const col = i % cols
    const row = Math.floor(i / cols)
    const x = startX + col * (tile + gap)
    const y = startY + row * (tile + gap)

    // Tile frame
    ctx.fillStyle = '#ffffff'
    ctx.beginPath()
    ctx.roundRect(x, y, tile, tile, 14)
    ctx.fill()

    const img = g.cover ? await loadImage(g.cover) : null
    if (img) {
      ctx.save()
      ctx.beginPath()
      ctx.roundRect(x + 5, y + 5, tile - 10, tile - 10, 10)
      ctx.clip()
      ctx.drawImage(img, x + 5, y + 5, tile - 10, tile - 10)
      ctx.restore()
    } else {
      ctx.fillStyle = g.accent || '#58b032'
      ctx.beginPath()
      ctx.roundRect(x + 5, y + 5, tile - 10, tile - 10, 10)
      ctx.fill()
    }

    if (g.id === insertedId) {
      ctx.fillStyle = '#10b981'
      ctx.beginPath()
      ctx.arc(x + tile - 8, y + 8, 6, 0, Math.PI * 2)
      ctx.fill()
    }

    if (g.id === selectedId) {
      ctx.strokeStyle = '#18c8d8'
      ctx.lineWidth = 5
      ctx.beginPath()
      ctx.roundRect(x - 3, y - 3, tile + 6, tile + 6, 16)
      ctx.stroke()
    }
  }

  // Bottom bar
  ctx.fillStyle = 'rgba(255,255,255,0.92)'
  ctx.fillRect(0, h - 42, w, 42)
  ctx.strokeStyle = '#bfd5e6'
  ctx.beginPath()
  ctx.moveTo(0, h - 42)
  ctx.lineTo(w, h - 42)
  ctx.stroke()
  ctx.fillStyle = '#2c3e50'
  ctx.font = '700 16px "Noto Sans SC", sans-serif'
  ctx.fillText('说明书', w * 0.25, h - 15)
  ctx.fillText('はじめる / 启动', w * 0.75, h - 15)

  tex.needsUpdate = true
}
