import * as THREE from 'three'
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js'
import { CSS3DRenderer, CSS3DObject } from 'three/examples/jsm/renderers/CSS3DRenderer.js'
import {
  createCreeperLidTextures,
  createCuttingMatTexture,
  createBoxCoverTexture,
  createBoxSpineTexture,
  createCartridgeLabelTexture,
  createButtonCapTexture,
  createShellTextTexture,
} from './textures.js'

function roundedRectShape(w, h, r) {
  const s = new THREE.Shape()
  const hw = w / 2
  const hh = h / 2
  const rad = Math.min(r, hw, hh)
  s.moveTo(-hw + rad, -hh)
  s.lineTo(hw - rad, -hh)
  s.quadraticCurveTo(hw, -hh, hw, -hh + rad)
  s.lineTo(hw, hh - rad)
  s.quadraticCurveTo(hw, hh, hw - rad, hh)
  s.lineTo(-hw + rad, hh)
  s.quadraticCurveTo(-hw, hh, -hw, hh - rad)
  s.lineTo(-hw, -hh + rad)
  s.quadraticCurveTo(-hw, -hh, -hw + rad, -hh)
  return s
}

function createCartridgeShape(w = 1.0, h = 1.0) {
  const s = new THREE.Shape()
  const hw = w / 2
  const hh = h / 2
  const tabW = w * 0.14
  const tabH = h * 0.2
  const ch = w * 0.08
  const r = w * 0.04

  s.moveTo(-hw + ch, -hh)
  s.lineTo(hw - r, -hh)
  s.quadraticCurveTo(hw, -hh, hw, -hh + r)
  s.lineTo(hw, hh - tabH - r)
  s.lineTo(hw + tabW - r, hh - tabH)
  s.quadraticCurveTo(hw + tabW, hh - tabH, hw + tabW, hh - tabH + r)
  s.lineTo(hw + tabW, hh - r)
  s.quadraticCurveTo(hw + tabW, hh, hw + tabW - r, hh)
  s.lineTo(-hw + r, hh)
  s.quadraticCurveTo(-hw, hh, -hw, hh - r)
  s.lineTo(-hw, -hh + ch)
  s.closePath()
  return s
}

function easeInOutCubic(t) {
  return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2
}

function easeOutBack(t) {
  const c1 = 1.70158
  const c3 = c1 + 1
  return 1 + c3 * Math.pow(t - 1, 3) + c1 * Math.pow(t - 1, 2)
}

export class N2DSLLStage {
  constructor(
    webglContainer,
    cssContainer,
    {
      games,
      topScreenEl,
      bottomScreenEl,
      onSelectCartridge,
      onClickConsole,
      onClickCase,
      onHardwareButton,
      onStageEvent,
    }
  ) {
    this.container = webglContainer
    this.cssContainer = cssContainer
    this.games = games
    this.topScreenEl = topScreenEl
    this.bottomScreenEl = bottomScreenEl
    this.onSelectCartridge = onSelectCartridge
    this.onClickConsole = onClickConsole
    this.onClickCase = onClickCase
    this.onHardwareButton = onHardwareButton
    this.onStageEvent = onStageEvent

    this.disposed = false
    this.clock = new THREE.Clock()
    this.raycaster = new THREE.Raycaster()
    this.pointer = new THREE.Vector2()
    this.pointerDownPos = { x: 0, y: 0 }
    this.interactables = []
    this.hwButtonMeshes = new Map()
    this.hwButtonPress = new Map()

    // Mode & animation targets
    // lidOpenTarget: 0 = closed (Creeper lid), 0.84 = natural open desk angle (~151°), 1.0 = unfolded flat (180°!)
    this.isPlayMode = false
    this.lidOpenTarget = 0.84
    this.lidOpenCurrent = 0.84
    this.caseOpenTarget = 0
    this.caseOpenCurrent = 0
    this.slotFlapTarget = 0
    this.slotFlapCurrent = 0

    // Cartridge state: 'in-case' | 'floating' | 'inserting' | 'inserted' | 'ejecting'
    this.cartState = 'in-case'
    this.cartAnimT = 0
    this.cartAnimDuration = 1.15
    this.activeCaseGame = games[0]
    this.insertedGameId = games[0]?.id || null
    this.cartridgeMeshMap = new Map()

    this.camLerp = null
    this.autoOrbitInspect = false

    // Scratch vectors for screen visibility test
    this._tmpPos = new THREE.Vector3()
    this._tmpQuat = new THREE.Quaternion()
    this._tmpNormal = new THREE.Vector3()
    this._tmpToCam = new THREE.Vector3()

    this._initRenderers()
    this._initLightsAndDesk()
    this._buildConsole()
    this._attachCSS3DScreens()
    this._buildGameCase()
    this._buildAcrylicRack()
    this._bindEvents()

    this.setCameraPreset('desk', true)
    this.setCaseGame(this.games[0], false)
    this._loop()
  }

  _initRenderers() {
    const w = this.container.clientWidth || window.innerWidth
    const h = this.container.clientHeight || window.innerHeight

    this.scene = new THREE.Scene()
    this.scene.background = new THREE.Color('#27221d')
    this.scene.fog = new THREE.Fog('#27221d', 20, 46)

    this.cssScene = new THREE.Scene()

    this.camera = new THREE.PerspectiveCamera(36, w / h, 0.1, 100)
    this.camera.position.set(1.05, 5.9, 8.2)

    this.renderer = new THREE.WebGLRenderer({
      antialias: true,
      alpha: false,
      powerPreference: 'high-performance',
    })
    this.renderer.setSize(w, h)
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2))
    this.renderer.shadowMap.enabled = true
    this.renderer.shadowMap.type = THREE.PCFSoftShadowMap
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping
    this.renderer.toneMappingExposure = 1.1
    this.container.appendChild(this.renderer.domElement)

    // Synchronized CSS3DRenderer for razor-sharp live interactive dual screens directly on the 3D console!
    this.cssRenderer = new CSS3DRenderer()
    this.cssRenderer.setSize(w, h)
    this.cssRenderer.domElement.style.position = 'absolute'
    this.cssRenderer.domElement.style.inset = '0'
    this.cssRenderer.domElement.style.pointerEvents = 'none'
    this.cssContainer.appendChild(this.cssRenderer.domElement)

    this.controls = new OrbitControls(this.camera, this.renderer.domElement)
    this.controls.enableDamping = true
    this.controls.dampingFactor = 0.065
    this.controls.minDistance = 2.8
    this.controls.maxDistance = 16
    this.controls.maxPolarAngle = Math.PI * 0.48
    this.controls.target.set(0.85, 0.55, -0.1)
  }

  _initLightsAndDesk() {
    const hemi = new THREE.HemisphereLight('#fff8ec', '#4a3d31', 1.0)
    this.scene.add(hemi)

    const key = new THREE.DirectionalLight('#fff6e5', 1.6)
    key.position.set(5, 12, 6)
    key.castShadow = true
    key.shadow.mapSize.set(2048, 2048)
    key.shadow.camera.near = 2
    key.shadow.camera.far = 28
    key.shadow.camera.left = -10
    key.shadow.camera.right = 10
    key.shadow.camera.top = 10
    key.shadow.camera.bottom = -10
    key.shadow.bias = -0.0005
    this.scene.add(key)

    const rim = new THREE.DirectionalLight('#b5e8ff', 0.52)
    rim.position.set(-7, 6, -6)
    this.scene.add(rim)

    const emeraldBounce = new THREE.PointLight('#7ce045', 0.3, 10)
    emeraldBounce.position.set(-1.5, 1.4, 2.2)
    this.scene.add(emeraldBounce)

    // Warm studio cutting-mat workbench surface (matching 3ds.mp4!)
    const matTex = createCuttingMatTexture()
    const desk = new THREE.Mesh(
      new THREE.PlaneGeometry(36, 26),
      new THREE.MeshStandardMaterial({
        map: matTex,
        roughness: 0.88,
        metalness: 0.02,
      })
    )
    desk.rotation.x = -Math.PI / 2
    desk.position.y = 0
    desk.receiveShadow = true
    this.scene.add(desk)
  }

  _registerHwButton(name, mesh) {
    mesh.userData = { hitType: 'hw-btn', btn: name, restY: mesh.position.y }
    this.hwButtonMeshes.set(name, mesh)
    this.hwButtonPress.set(name, 0)
    this.interactables.push(mesh)
  }

  triggerHwButtonVisual(name) {
    if (this.hwButtonPress.has(name)) {
      this.hwButtonPress.set(name, 1.0)
    }
  }

  _buildConsole() {
    this.consoleRoot = new THREE.Group()
    this.consoleRoot.position.set(-0.95, 0.2, 0.35)
    this.scene.add(this.consoleRoot)

    const greenShellMat = new THREE.MeshStandardMaterial({
      color: '#7ec342',
      roughness: 0.44,
      metalness: 0.04,
    })
    const darkGreenTrimMat = new THREE.MeshStandardMaterial({
      color: '#67aa31',
      roughness: 0.52,
      metalness: 0.05,
    })
    const glossyBlackMat = new THREE.MeshStandardMaterial({
      color: '#111417',
      roughness: 0.14,
      metalness: 0.15,
    })
    const matteBlackBtnMat = new THREE.MeshStandardMaterial({
      color: '#25282c',
      roughness: 0.55,
      metalness: 0.06,
    })
    const circlePadMat = new THREE.MeshStandardMaterial({
      color: '#cfd4da',
      roughness: 0.42,
      metalness: 0.06,
    })

    const bodyW = 4.65
    const bodyD = 2.55
    const baseH = 0.28
    this._consoleDims = { bodyW, bodyD, baseH }

    // --- LOWER BODY ---
    const lowerShape = roundedRectShape(bodyW, bodyD, 0.32)
    const lowerGeo = new THREE.ExtrudeGeometry(lowerShape, {
      depth: baseH,
      bevelEnabled: true,
      bevelSegments: 4,
      steps: 1,
      bevelSize: 0.045,
      bevelThickness: 0.045,
    })
    lowerGeo.rotateX(Math.PI / 2)
    const lowerBody = new THREE.Mesh(lowerGeo, greenShellMat)
    lowerBody.position.y = baseH
    lowerBody.castShadow = true
    lowerBody.receiveShadow = true
    lowerBody.userData = { hitType: 'console' }
    this.consoleRoot.add(lowerBody)
    this.interactables.push(lowerBody)

    // Recessed bottom screen black bezel backing (live CSS3D bottom screen sits right flush on top!)
    const botScrW = 2.12
    const botScrH = 1.59
    const botFrame = new THREE.Mesh(
      new THREE.BoxGeometry(botScrW + 0.12, 0.03, botScrH + 0.12),
      matteBlackBtnMat
    )
    botFrame.position.set(0, baseH + 0.038, 0.08)
    botFrame.userData = { hitType: 'console' }
    this.consoleRoot.add(botFrame)
    this.interactables.push(botFrame)

    const botBacking = new THREE.Mesh(
      new THREE.PlaneGeometry(botScrW, botScrH),
      new THREE.MeshBasicMaterial({ color: '#0d1117' })
    )
    botBacking.rotation.x = -Math.PI / 2
    botBacking.position.set(0, baseH + 0.055, 0.08)
    this.consoleRoot.add(botBacking)

    // Left Controls: Circle Pad well + clickable Circle Pad
    const padWell = new THREE.Mesh(
      new THREE.CylinderGeometry(0.36, 0.38, 0.03, 32),
      darkGreenTrimMat
    )
    padWell.position.set(-1.72, baseH + 0.038, -0.44)
    this.consoleRoot.add(padWell)

    const circlePad = new THREE.Mesh(
      new THREE.CylinderGeometry(0.28, 0.3, 0.075, 32),
      circlePadMat
    )
    circlePad.position.set(-1.72, baseH + 0.068, -0.44)
    circlePad.castShadow = true
    this.consoleRoot.add(circlePad)
    this._registerHwButton('circle', circlePad)

    // Left D-Pad (+) with 4 individual clickable arms!
    const dpadCenter = new THREE.Mesh(new THREE.BoxGeometry(0.2, 0.07, 0.2), matteBlackBtnMat)
    dpadCenter.position.set(-1.72, baseH + 0.06, 0.42)
    this.consoleRoot.add(dpadCenter)

    const dpadArms = [
      { key: 'up', x: -1.72, z: 0.23, w: 0.19, d: 0.2 },
      { key: 'down', x: -1.72, z: 0.61, w: 0.19, d: 0.2 },
      { key: 'left', x: -1.91, z: 0.42, w: 0.2, d: 0.19 },
      { key: 'right', x: -1.53, z: 0.42, w: 0.2, d: 0.19 },
    ]
    dpadArms.forEach((a) => {
      const arm = new THREE.Mesh(new THREE.BoxGeometry(a.w, 0.072, a.d), matteBlackBtnMat)
      arm.position.set(a.x, baseH + 0.062, a.z)
      arm.castShadow = true
      this.consoleRoot.add(arm)
      this._registerHwButton(a.key, arm)
    })

    // Left HOME button with crisp house icon cap
    const homeTex = createButtonCapTexture('HOME', { bg: '#73b839', fg: '#2b5012', ring: true })
    const homeBtn = new THREE.Mesh(
      new THREE.CylinderGeometry(0.135, 0.14, 0.045, 24),
      [
        darkGreenTrimMat,
        new THREE.MeshStandardMaterial({ map: homeTex, roughness: 0.4 }),
        darkGreenTrimMat,
      ]
    )
    homeBtn.position.set(-1.52, baseH + 0.044, 0.96)
    homeBtn.rotation.y = Math.PI / 2
    this.consoleRoot.add(homeBtn)
    this._registerHwButton('home', homeBtn)

    // Right C-Stick nub
    const cStick = new THREE.Mesh(
      new THREE.CylinderGeometry(0.115, 0.12, 0.06, 20),
      circlePadMat
    )
    cStick.position.set(1.42, baseH + 0.062, -0.68)
    this.consoleRoot.add(cStick)
    this._registerHwButton('circle', cStick)

    // Right A / B / X / Y dark buttons with crisp embossed letter caps!
    const abxySpecs = [
      { key: 'a', label: 'A', x: 1.94, z: -0.18, fg: '#b5ee88' },
      { key: 'b', label: 'B', x: 1.69, z: 0.08, fg: '#aeb8c4' },
      { key: 'x', label: 'X', x: 1.69, z: -0.44, fg: '#aeb8c4' },
      { key: 'y', label: 'Y', x: 1.44, z: -0.18, fg: '#aeb8c4' },
    ]
    abxySpecs.forEach((b) => {
      const capTex = createButtonCapTexture(b.label, { bg: '#25282c', fg: b.fg })
      const capMat = new THREE.MeshStandardMaterial({ map: capTex, roughness: 0.45, metalness: 0.08 })
      const btn = new THREE.Mesh(
        new THREE.CylinderGeometry(0.132, 0.138, 0.068, 24),
        [matteBlackBtnMat, capMat, matteBlackBtnMat]
      )
      btn.position.set(b.x, baseH + 0.062, b.z)
      btn.rotation.y = Math.PI / 2
      btn.castShadow = true
      this.consoleRoot.add(btn)
      this._registerHwButton(b.key, btn)
    })

    // START & SELECT green buttons + crisp printed shell labels
    const ssSpecs = [
      { key: 'start', text: 'START', z: 0.62 },
      { key: 'select', text: 'SELECT', z: 0.92 },
    ]
    ssSpecs.forEach((s) => {
      const btn = new THREE.Mesh(
        new THREE.CylinderGeometry(0.085, 0.09, 0.048, 20),
        darkGreenTrimMat
      )
      btn.position.set(1.42, baseH + 0.048, s.z)
      this.consoleRoot.add(btn)
      this._registerHwButton(s.key, btn)

      const lbl = new THREE.Mesh(
        new THREE.PlaneGeometry(0.46, 0.12),
        new THREE.MeshBasicMaterial({
          map: createShellTextTexture(s.text),
          transparent: true,
          depthWrite: false,
        })
      )
      lbl.rotation.x = -Math.PI / 2
      lbl.position.set(1.78, baseH + 0.048, s.z)
      this.consoleRoot.add(lbl)
    })

    // Shoulder buttons L / R (clickable to switch between Desk & Play!)
    ;[
      { key: 'l', x: -1.85 },
      { key: 'r', x: 1.85 },
    ].forEach((sh) => {
      const shoulder = new THREE.Mesh(
        new THREE.BoxGeometry(0.86, 0.16, 0.18),
        matteBlackBtnMat
      )
      shoulder.position.set(sh.x, baseH * 0.62, -bodyD / 2 - 0.05)
      this.consoleRoot.add(shoulder)
      this._registerHwButton(sh.key, shoulder)
    })

    // Glowing Power (cyan-blue) & Wireless (amber) LEDs on front-right lip
    this.powerLedMat = new THREE.MeshStandardMaterial({
      color: '#25d0ff',
      emissive: '#1cc8ff',
      emissiveIntensity: 2.2,
      roughness: 0.2,
    })
    const powerLed = new THREE.Mesh(new THREE.BoxGeometry(0.11, 0.03, 0.04), this.powerLedMat)
    powerLed.position.set(1.22, baseH + 0.015, bodyD / 2 + 0.03)
    this.consoleRoot.add(powerLed)

    const wifiLed = new THREE.Mesh(
      new THREE.BoxGeometry(0.11, 0.03, 0.04),
      new THREE.MeshStandardMaterial({
        color: '#ffbe30',
        emissive: '#ffaa11',
        emissiveIntensity: 1.5,
      })
    )
    wifiLed.position.set(1.62, baseH + 0.015, bodyD / 2 + 0.03)
    this.consoleRoot.add(wifiLed)

    // --- FRONT-LEFT GAME CARD SLOT + HINGED DUST COVER ---
    const slotRecess = new THREE.Mesh(
      new THREE.BoxGeometry(1.06, 0.13, 0.22),
      new THREE.MeshStandardMaterial({ color: '#111417', roughness: 0.8 })
    )
    slotRecess.position.set(-1.18, baseH * 0.52, bodyD / 2 - 0.02)
    this.consoleRoot.add(slotRecess)

    this.slotFlapPivot = new THREE.Group()
    this.slotFlapPivot.position.set(-1.18, baseH * 0.52 - 0.08, bodyD / 2 + 0.05)
    const flapMesh = new THREE.Mesh(new THREE.BoxGeometry(1.12, 0.16, 0.045), darkGreenTrimMat)
    flapMesh.position.set(0, 0.08, 0)
    this.slotFlapPivot.add(flapMesh)
    this.consoleRoot.add(this.slotFlapPivot)

    this.slotEntryWorldAnchor = new THREE.Object3D()
    this.slotEntryWorldAnchor.position.set(-1.18, baseH * 0.54, bodyD / 2 + 0.92)
    this.consoleRoot.add(this.slotEntryWorldAnchor)

    this.slotSeatedWorldAnchor = new THREE.Object3D()
    this.slotSeatedWorldAnchor.position.set(-1.18, baseH * 0.54, bodyD / 2 - 0.34)
    this.consoleRoot.add(this.slotSeatedWorldAnchor)

    // --- CYLINDRICAL HINGE WITH CENTER CAMERA & MIC ---
    const hingeRadius = 0.175
    const hingeMesh = new THREE.Mesh(
      new THREE.CylinderGeometry(hingeRadius, hingeRadius, 2.95, 28),
      greenShellMat
    )
    hingeMesh.rotation.z = Math.PI / 2
    hingeMesh.position.set(0, baseH + 0.12, -bodyD / 2 + 0.08)
    hingeMesh.castShadow = true
    this.consoleRoot.add(hingeMesh)

    // Camera lens facing straight UP on top of hinge when unfolded!
    const camLens = new THREE.Mesh(
      new THREE.CylinderGeometry(0.065, 0.065, 0.04, 20),
      glossyBlackMat
    )
    camLens.position.set(0, baseH + 0.12 + hingeRadius - 0.008, -bodyD / 2 + 0.08)
    this.consoleRoot.add(camLens)

    const micHole = new THREE.Mesh(
      new THREE.CylinderGeometry(0.025, 0.025, 0.04, 12),
      glossyBlackMat
    )
    micHole.position.set(0.45, baseH + 0.12 + hingeRadius - 0.008, -bodyD / 2 + 0.08)
    this.consoleRoot.add(micHole)

    // --- ARTICULATED UPPER LID (MINECRAFT CREEPER EDITION!) ---
    this.lidPivot = new THREE.Group()
    this.lidPivot.position.set(0, baseH + 0.14, -bodyD / 2 + 0.08)
    this.consoleRoot.add(this.lidPivot)

    const lidThick = 0.16
    const lidShape = roundedRectShape(bodyW, bodyD, 0.32)
    const lidGeo = new THREE.ExtrudeGeometry(lidShape, {
      depth: lidThick,
      bevelEnabled: true,
      bevelSegments: 4,
      steps: 1,
      bevelSize: 0.04,
      bevelThickness: 0.04,
    })
    lidGeo.rotateX(Math.PI / 2)

    const lidShell = new THREE.Mesh(lidGeo, greenShellMat)
    lidShell.position.set(0, lidThick + 0.04, bodyD / 2 - 0.08)
    lidShell.castShadow = true
    lidShell.receiveShadow = true
    lidShell.userData = { hitType: 'console' }
    this.lidPivot.add(lidShell)
    this.interactables.push(lidShell)

    // Outer Lid: Embossed Minecraft Creeper Pixel Face Plate!
    const { colorTex, bumpTex } = createCreeperLidTextures()
    const creeperPlate = new THREE.Mesh(
      new THREE.PlaneGeometry(bodyW - 0.24, bodyD - 0.24),
      new THREE.MeshStandardMaterial({
        map: colorTex,
        bumpMap: bumpTex,
        bumpScale: 0.045,
        roughness: 0.42,
        metalness: 0.04,
      })
    )
    creeperPlate.rotation.x = -Math.PI / 2
    creeperPlate.position.set(0, lidThick + 0.082, bodyD / 2 - 0.08)
    creeperPlate.userData = { hitType: 'console' }
    this.lidPivot.add(creeperPlate)
    this.interactables.push(creeperPlate)

    // Inner Upper Bezel: Glossy Black Glass Frame
    const innerBezel = new THREE.Mesh(
      new THREE.ShapeGeometry(roundedRectShape(bodyW - 0.2, bodyD - 0.2, 0.24)),
      glossyBlackMat
    )
    innerBezel.rotation.x = Math.PI / 2
    innerBezel.position.set(0, -0.004, bodyD / 2 - 0.08)
    innerBezel.userData = { hitType: 'console' }
    this.lidPivot.add(innerBezel)
    this.interactables.push(innerBezel)

    // Upper Wide Screen dark backing (live CSS3D top screen aligns right on top!)
    const topScrW = 2.88
    const topScrH = 1.728
    const topBacking = new THREE.Mesh(
      new THREE.PlaneGeometry(topScrW, topScrH),
      new THREE.MeshBasicMaterial({ color: '#0b0e14' })
    )
    topBacking.rotation.x = Math.PI / 2
    topBacking.position.set(0, -0.009, bodyD / 2 - 0.08)
    this.lidPivot.add(topBacking)

    // Anchor objects inside WebGL scene so CSS3DObjects copy exact world matrix every frame!
    this.topScreenAnchor = new THREE.Object3D()
    this.topScreenAnchor.position.set(0, -0.012, bodyD / 2 - 0.08)
    this.topScreenAnchor.rotation.x = Math.PI / 2
    this.lidPivot.add(this.topScreenAnchor)

    this.botScreenAnchor = new THREE.Object3D()
    this.botScreenAnchor.position.set(0, baseH + 0.06, 0.08)
    this.botScreenAnchor.rotation.x = -Math.PI / 2
    this.consoleRoot.add(this.botScreenAnchor)
  }

  _attachCSS3DScreens() {
    if (this.topScreenEl) {
      this.topScreenEl.style.backfaceVisibility = 'hidden'
      this.topScreenEl.style.webkitBackfaceVisibility = 'hidden'
      this.topCSSObj = new CSS3DObject(this.topScreenEl)
      this.topCSSObj.scale.setScalar(2.88 / 500)
      this.cssScene.add(this.topCSSObj)
    }

    if (this.bottomScreenEl) {
      this.bottomScreenEl.style.backfaceVisibility = 'hidden'
      this.bottomScreenEl.style.webkitBackfaceVisibility = 'hidden'
      this.botCSSObj = new CSS3DObject(this.bottomScreenEl)
      this.botCSSObj.scale.setScalar(2.12 / 420)
      this.cssScene.add(this.botCSSObj)
    }
  }

  _syncCSS3DScreens() {
    this.consoleRoot.updateMatrixWorld(true)

    const syncOne = (cssObj, anchor, minLidOpen) => {
      if (!cssObj || !anchor) return
      anchor.getWorldPosition(this._tmpPos)
      anchor.getWorldQuaternion(this._tmpQuat)
      cssObj.position.copy(this._tmpPos)
      cssObj.quaternion.copy(this._tmpQuat)

      // Compute world normal of screen (+Z in local CSS3D space)
      this._tmpNormal.set(0, 0, 1).applyQuaternion(this._tmpQuat)
      this._tmpToCam.subVectors(this.camera.position, this._tmpPos).normalize()
      const facingCam = this._tmpNormal.dot(this._tmpToCam) > 0.06
      const shouldShow = this.lidOpenCurrent >= minLidOpen && facingCam

      const el = cssObj.element
      if (shouldShow) {
        el.style.visibility = 'visible'
        el.style.opacity = '1'
        el.style.pointerEvents = this.isPlayMode ? 'auto' : 'none'
      } else {
        el.style.visibility = 'hidden'
        el.style.opacity = '0'
        el.style.pointerEvents = 'none'
      }
    }

    syncOne(this.topCSSObj, this.topScreenAnchor, 0.12)
    syncOne(this.botCSSObj, this.botScreenAnchor, 0.16)
  }

  _createCartridgeMesh(game, scale = 1.0) {
    const group = new THREE.Group()
    const w = 0.86 * scale
    const h = 0.84 * scale
    const thick = 0.085 * scale

    const cartShape = createCartridgeShape(w, h)
    const geo = new THREE.ExtrudeGeometry(cartShape, {
      depth: thick,
      bevelEnabled: true,
      bevelSegments: 2,
      steps: 1,
      bevelSize: 0.012 * scale,
      bevelThickness: 0.012 * scale,
    })
    geo.translate(0, 0, -thick / 2)

    const plasticMat = new THREE.MeshStandardMaterial({
      color: '#cfd4da',
      roughness: 0.36,
      metalness: 0.06,
    })
    const body = new THREE.Mesh(geo, plasticMat)
    body.castShadow = true
    body.receiveShadow = true
    group.add(body)

    const labelMat = new THREE.MeshStandardMaterial({
      color: '#ffffff',
      roughness: 0.25,
      metalness: 0.05,
    })
    const labelMesh = new THREE.Mesh(new THREE.PlaneGeometry(w * 0.82, h * 0.82), labelMat)
    labelMesh.position.set(0, -0.01 * scale, thick / 2 + 0.014 * scale)
    group.add(labelMesh)

    createCartridgeLabelTexture(game).then((tex) => {
      if (!this.disposed) {
        labelMat.map = tex
        labelMat.needsUpdate = true
      }
    })

    const goldMat = new THREE.MeshStandardMaterial({
      color: '#e6b83c',
      roughness: 0.22,
      metalness: 0.88,
    })
    const pinCount = 13
    const pinAreaW = w * 0.72
    for (let i = 0; i < pinCount; i++) {
      const px = -pinAreaW / 2 + (i + 0.5) * (pinAreaW / pinCount)
      const pin = new THREE.Mesh(
        new THREE.PlaneGeometry((pinAreaW / pinCount) * 0.62, h * 0.22),
        goldMat
      )
      pin.rotation.y = Math.PI
      pin.position.set(px, -h * 0.28, -thick / 2 - 0.014 * scale)
      group.add(pin)
    }

    group.userData = { hitType: 'cartridge', gameId: game.id }
    body.userData = { hitType: 'cartridge', gameId: game.id }
    labelMesh.userData = { hitType: 'cartridge', gameId: game.id }
    return group
  }

  _buildGameCase() {
    this.caseRoot = new THREE.Group()
    this.caseRoot.position.set(4.15, 0.16, 0.72)
    this.caseRoot.rotation.y = -0.32
    this.scene.add(this.caseRoot)

    const caseW = 2.6
    const caseH = 2.6
    const halfThick = 0.12

    const whitePlasticMat = new THREE.MeshStandardMaterial({
      color: '#f2f4f7',
      roughness: 0.28,
      metalness: 0.05,
    })

    const trayMesh = new THREE.Mesh(
      new THREE.BoxGeometry(caseW, halfThick, caseH),
      whitePlasticMat
    )
    trayMesh.castShadow = true
    trayMesh.receiveShadow = true
    trayMesh.userData = { hitType: 'case' }
    this.caseRoot.add(trayMesh)
    this.interactables.push(trayMesh)

    const recessMat = new THREE.MeshStandardMaterial({ color: '#e2e6ec', roughness: 0.45 })
    const cartRecess = new THREE.Mesh(new THREE.BoxGeometry(1.16, 0.03, 1.12), recessMat)
    cartRecess.position.set(0.05, halfThick / 2 + 0.012, 0.02)
    this.caseRoot.add(cartRecess)

    ;[-0.56, 0.56].forEach((ox) => {
      const clip = new THREE.Mesh(new THREE.BoxGeometry(0.06, 0.08, 0.36), whitePlasticMat)
      clip.position.set(0.05 + ox, halfThick / 2 + 0.04, 0.02)
      this.caseRoot.add(clip)
    })

    this.caseSpineMat = new THREE.MeshStandardMaterial({ color: '#f5f7fa', roughness: 0.3 })
    const spineMesh = new THREE.Mesh(
      new THREE.BoxGeometry(0.08, halfThick * 2.05, caseH),
      this.caseSpineMat
    )
    spineMesh.position.set(-caseW / 2 - 0.02, halfThick * 0.52, 0)
    this.caseRoot.add(spineMesh)

    this.caseLidPivot = new THREE.Group()
    this.caseLidPivot.position.set(-caseW / 2, halfThick + 0.01, 0)
    this.caseRoot.add(this.caseLidPivot)

    const lidPanel = new THREE.Mesh(
      new THREE.BoxGeometry(caseW, halfThick * 0.9, caseH),
      whitePlasticMat
    )
    lidPanel.position.set(caseW / 2, halfThick * 0.45, 0)
    lidPanel.castShadow = true
    lidPanel.userData = { hitType: 'case' }
    this.caseLidPivot.add(lidPanel)
    this.interactables.push(lidPanel)

    this.caseCoverMat = new THREE.MeshStandardMaterial({
      color: '#ffffff',
      roughness: 0.2,
      metalness: 0.04,
    })
    const coverPlane = new THREE.Mesh(
      new THREE.PlaneGeometry(caseW - 0.08, caseH - 0.08),
      this.caseCoverMat
    )
    coverPlane.rotation.x = -Math.PI / 2
    coverPlane.position.set(caseW / 2, halfThick * 0.9 + 0.008, 0)
    coverPlane.userData = { hitType: 'case' }
    this.caseLidPivot.add(coverPlane)
    this.interactables.push(coverPlane)

    const manual = new THREE.Mesh(
      new THREE.BoxGeometry(1.9, 0.04, 2.0),
      new THREE.MeshStandardMaterial({ color: '#ffffff', roughness: 0.6 })
    )
    manual.position.set(caseW / 2 + 0.05, -0.015, 0)
    this.caseLidPivot.add(manual)

    this.caseCartAnchor = new THREE.Object3D()
    this.caseCartAnchor.position.set(0.05, halfThick / 2 + 0.075, 0.02)
    this.caseRoot.add(this.caseCartAnchor)

    this.activeCartridge = this._createCartridgeMesh(this.games[0], 1.0)
    this.scene.add(this.activeCartridge)
    this.interactables.push(...this.activeCartridge.children)
  }

  _buildAcrylicRack() {
    this.rackRoot = new THREE.Group()
    this.rackRoot.position.set(1.25, 0.04, -3.55)
    this.rackRoot.rotation.y = 0.04
    this.scene.add(this.rackRoot)

    const rackW = 7.4
    const rackH = 1.45
    const rackMat = new THREE.MeshPhysicalMaterial({
      color: '#eef6ff',
      roughness: 0.14,
      metalness: 0.05,
      transmission: 0.68,
      transparent: true,
      opacity: 0.58,
      thickness: 0.25,
    })

    const backPlate = new THREE.Mesh(new THREE.BoxGeometry(rackW, rackH, 0.12), rackMat)
    backPlate.position.set(0, rackH / 2 + 0.06, -0.1)
    backPlate.rotation.x = -0.16
    backPlate.castShadow = true
    this.rackRoot.add(backPlate)

    const baseFoot = new THREE.Mesh(new THREE.BoxGeometry(rackW + 0.2, 0.09, 0.72), rackMat)
    baseFoot.position.set(0, 0.045, 0.12)
    baseFoot.receiveShadow = true
    this.rackRoot.add(baseFoot)

    const spacing = 1.15
    const startX = -((this.games.length - 1) * spacing) / 2
    this.games.forEach((game, idx) => {
      const miniCart = this._createCartridgeMesh(game, 0.92)
      miniCart.position.set(startX + idx * spacing, 0.72, 0.03)
      miniCart.rotation.x = -0.16
      miniCart.userData = { hitType: 'rack-cart', gameId: game.id, baseY: 0.72 }
      miniCart.children.forEach((ch) => {
        ch.userData = { hitType: 'rack-cart', gameId: game.id }
      })
      this.rackRoot.add(miniCart)
      this.cartridgeMeshMap.set(game.id, miniCart)
      this.interactables.push(...miniCart.children)
    })
  }

  setCaseGame(game, openAfter = false) {
    if (!game) return
    this.activeCaseGame = game

    createBoxCoverTexture(game).then((tex) => {
      if (!this.disposed) {
        this.caseCoverMat.map = tex
        this.caseCoverMat.needsUpdate = true
      }
    })
    const spineTex = createBoxSpineTexture(game)
    if (spineTex && !this.disposed) {
      this.caseSpineMat.map = spineTex
      this.caseSpineMat.needsUpdate = true
    }

    const labelMesh = this.activeCartridge.children[1]
    if (labelMesh && labelMesh.material) {
      createCartridgeLabelTexture(game).then((tex) => {
        if (!this.disposed) {
          labelMesh.material.map = tex
          labelMesh.material.needsUpdate = true
        }
      })
    }
    this.activeCartridge.userData.gameId = game.id
    this.activeCartridge.children.forEach((ch) => {
      ch.userData.gameId = game.id
    })

    if (this.cartState !== 'inserting' && this.cartState !== 'ejecting') {
      this.cartState = this.insertedGameId === game.id ? 'inserted' : 'in-case'
    }
    if (openAfter) {
      this.openCase(true)
    }
  }

  /**
   * Seamlessly unfolds the 3D New Nintendo 2DS LL flat to 180° and glides the camera overhead!
   * Zero 2D modal swap — the real 3D console IS the playable UI!
   */
  enterPlayMode() {
    this.isPlayMode = true
    this.autoOrbitInspect = false
    this.controls.enabled = false
    this.lidOpenTarget = 1.0 // Full flat 180° unfold!
    this.setCameraPreset('play', false)
  }

  /**
   * Smoothly folds back to natural resting desk angle (~151°) and pulls camera back to the workbench!
   */
  exitPlayMode() {
    this.isPlayMode = false
    this.controls.enabled = true
    this.lidOpenTarget = 0.84
    this.setCameraPreset('desk', false)
  }

  setLidOpen(open) {
    this.lidOpenTarget = open ? (this.isPlayMode ? 1.0 : 0.84) : 0
    this.autoOrbitInspect = !open
    if (!open) {
      this.caseOpenTarget = 0
    }
  }

  openCase(open) {
    this.caseOpenTarget = open ? 1 : 0
  }

  extractCartridgeFromCase() {
    this.isPlayMode = false
    this.controls.enabled = true
    this.caseOpenTarget = 1
    this.cartState = 'floating'
    this.cartAnimT = 0
    this.cartAnimDuration = 0.72
    this.setCameraPreset('case-open')
  }

  insertCartridgeIntoConsole(game) {
    this.isPlayMode = false
    this.controls.enabled = true
    if (game && game.id !== this.activeCaseGame?.id) {
      this.setCaseGame(game, true)
    }
    this.lidOpenTarget = 0.84
    this.caseOpenTarget = 1
    this.slotFlapTarget = 1
    this.cartState = 'inserting'
    this.cartAnimT = 0
    this.cartAnimDuration = 1.45
    this.setCameraPreset('slot-insert')
  }

  ejectCartridgeFromConsole() {
    this.isPlayMode = false
    this.controls.enabled = true
    this.slotFlapTarget = 1
    this.caseOpenTarget = 1
    this.cartState = 'ejecting'
    this.cartAnimT = 0
    this.cartAnimDuration = 1.05
    this.setCameraPreset('desk')
  }

  _computePlayCameraPose() {
    // Unfolded 180° console world bounds:
    // center X = -0.95, Z spans [-3.395, +1.625] -> center Z = -0.885, total H = 5.02, W = 4.75
    const aspect = this.camera.aspect || 16 / 9
    const halfFovRad = THREE.MathUtils.degToRad(this.camera.fov / 2)
    const tanHalf = Math.tan(halfFovRad)
    // Fit 5.65 vertical units (leaving room for the 54px top bar!) and 5.4 horizontal units
    const distV = (5.75 / 2) / tanHalf
    const distH = (5.45 / 2) / (tanHalf * aspect)
    const dist = Math.max(distV, distH)
    const cx = -0.95
    // Slight -Z offset shifts console slightly downward on screen to clear top navbar cleanly
    const cz = -1.04
    return {
      pos: new THREE.Vector3(cx, 0.34 + dist, cz + 0.08),
      target: new THREE.Vector3(cx, 0.34, cz),
    }
  }

  setCameraPreset(preset, immediate = false) {
    this.autoOrbitInspect = preset === 'inspect-lid'
    const playPose = this._computePlayCameraPose()
    const presets = {
      desk: { pos: new THREE.Vector3(0.45, 6.25, 8.85), target: new THREE.Vector3(0.15, 0.55, -0.05) },
      'case-open': { pos: new THREE.Vector3(4.2, 3.85, 4.25), target: new THREE.Vector3(3.65, 0.65, 0.62) },
      'slot-insert': { pos: new THREE.Vector3(-2.15, 2.25, 4.55), target: new THREE.Vector3(-1.85, 0.42, 1.35) },
      'inspect-lid': { pos: new THREE.Vector3(-1.3, 4.6, 4.35), target: new THREE.Vector3(-0.95, 0.5, 0.35) },
      rack: { pos: new THREE.Vector3(1.25, 2.95, 1.45), target: new THREE.Vector3(1.25, 0.75, -3.35) },
      play: playPose,
    }
    const p = presets[preset] || presets.desk
    if (immediate) {
      this.camera.position.copy(p.pos)
      this.controls.target.copy(p.target)
      this.camera.lookAt(p.target)
      this.controls.update()
      this.camLerp = null
      return
    }
    this.camLerp = {
      startPos: this.camera.position.clone(),
      endPos: p.pos.clone(),
      startTarget: this.controls.target.clone(),
      endTarget: p.target.clone(),
      t: 0,
      dur: preset === 'play' ? 0.88 : 0.75,
    }
  }

  _getWorldPose(obj) {
    const pos = new THREE.Vector3()
    const quat = new THREE.Quaternion()
    obj.getWorldPosition(pos)
    obj.getWorldQuaternion(quat)
    return { pos, quat }
  }

  _updateCartridgeAnimation(dt, elapsed) {
    const casePose = this._getWorldPose(this.caseCartAnchor)
    const flatInCaseQuat = casePose.quat.clone().multiply(
      new THREE.Quaternion().setFromEuler(new THREE.Euler(-Math.PI / 2, 0, 0))
    )

    const floatPos = casePose.pos.clone().add(new THREE.Vector3(-0.35, 1.38, 0.42))
    const floatQuat = new THREE.Quaternion().setFromEuler(
      new THREE.Euler(-0.18, -0.25 + Math.sin(elapsed * 1.4) * 0.35, 0)
    )

    const entryPose = this._getWorldPose(this.slotEntryWorldAnchor)
    const seatedPose = this._getWorldPose(this.slotSeatedWorldAnchor)
    const slotQuat = new THREE.Quaternion().setFromEuler(new THREE.Euler(-Math.PI / 2, 0, 0))

    if (this.cartState === 'in-case') {
      this.activeCartridge.visible = true
      this.activeCartridge.position.copy(casePose.pos)
      this.activeCartridge.quaternion.copy(flatInCaseQuat)
      this.slotFlapTarget = 0
    } else if (this.cartState === 'floating') {
      this.activeCartridge.visible = true
      this.cartAnimT = Math.min(1, this.cartAnimT + dt / this.cartAnimDuration)
      const e = easeOutBack(this.cartAnimT)
      this.activeCartridge.position.lerpVectors(casePose.pos, floatPos, Math.min(1, e))
      this.activeCartridge.position.y += Math.sin(elapsed * 2.6) * 0.04 * this.cartAnimT
      this.activeCartridge.quaternion.slerpQuaternions(
        flatInCaseQuat,
        floatQuat,
        easeInOutCubic(this.cartAnimT)
      )
    } else if (this.cartState === 'inserting') {
      this.activeCartridge.visible = true
      this.cartAnimT = Math.min(1, this.cartAnimT + dt / this.cartAnimDuration)
      const t = this.cartAnimT
      if (t < 0.58) {
        const p = easeInOutCubic(t / 0.58)
        const arc = new THREE.Vector3().lerpVectors(floatPos, entryPose.pos, p)
        arc.y += Math.sin(p * Math.PI) * 1.15
        this.activeCartridge.position.copy(arc)
        this.activeCartridge.quaternion.slerpQuaternions(floatQuat, slotQuat, p)
      } else {
        const p = easeInOutCubic((t - 0.58) / 0.42)
        this.activeCartridge.position.lerpVectors(entryPose.pos, seatedPose.pos, p)
        this.activeCartridge.quaternion.copy(slotQuat)
      }
      if (t >= 1) {
        this.cartState = 'inserted'
        this.slotFlapTarget = 0
        this.insertedGameId = this.activeCaseGame?.id
        this.onStageEvent?.('cartridge-seated', this.activeCaseGame)
      }
    } else if (this.cartState === 'inserted') {
      this.activeCartridge.position.copy(seatedPose.pos)
      this.activeCartridge.quaternion.copy(slotQuat)
      this.activeCartridge.visible = this.slotFlapCurrent > 0.15
    } else if (this.cartState === 'ejecting') {
      this.activeCartridge.visible = true
      this.cartAnimT = Math.min(1, this.cartAnimT + dt / this.cartAnimDuration)
      const t = this.cartAnimT
      if (t < 0.35) {
        const p = easeInOutCubic(t / 0.35)
        this.activeCartridge.position.lerpVectors(seatedPose.pos, entryPose.pos, p)
        this.activeCartridge.quaternion.copy(slotQuat)
      } else {
        const p = easeInOutCubic((t - 0.35) / 0.65)
        const arc = new THREE.Vector3().lerpVectors(entryPose.pos, casePose.pos, p)
        arc.y += Math.sin(p * Math.PI) * 1.25
        this.activeCartridge.position.copy(arc)
        this.activeCartridge.quaternion.slerpQuaternions(slotQuat, flatInCaseQuat, p)
      }
      if (t >= 1) {
        this.cartState = 'in-case'
        this.slotFlapTarget = 0
        this.onStageEvent?.('cartridge-ejected', this.activeCaseGame)
      }
    }
  }

  _bindEvents() {
    this._onResize = () => {
      if (this.disposed || !this.container) return
      const w = this.container.clientWidth || window.innerWidth
      const h = this.container.clientHeight || window.innerHeight
      this.camera.aspect = w / h
      this.camera.updateProjectionMatrix()
      this.renderer.setSize(w, h)
      this.cssRenderer.setSize(w, h)
      if (this.isPlayMode && !this.camLerp) {
        const pose = this._computePlayCameraPose()
        this.camera.position.copy(pose.pos)
        this.controls.target.copy(pose.target)
        this.camera.lookAt(pose.target)
      }
    }
    window.addEventListener('resize', this._onResize)

    const dom = this.renderer.domElement
    this._onPointerDown = (e) => {
      this.pointerDownPos = { x: e.clientX, y: e.clientY }
      if (!this.isPlayMode) {
        this.camLerp = null
        this.autoOrbitInspect = false
      }
    }
    this._onPointerUp = (e) => {
      const dist = Math.hypot(e.clientX - this.pointerDownPos.x, e.clientY - this.pointerDownPos.y)
      if (dist > 6) return
      const rect = dom.getBoundingClientRect()
      this.pointer.x = ((e.clientX - rect.left) / rect.width) * 2 - 1
      this.pointer.y = -((e.clientY - rect.top) / rect.height) * 2 + 1
      this.raycaster.setFromCamera(this.pointer, this.camera)
      const hits = this.raycaster.intersectObjects(this.interactables, false)
      if (!hits.length) return
      const hit = hits[0].object.userData
      if (!hit) return

      if (hit.hitType === 'hw-btn' && hit.btn) {
        if (this.isPlayMode) {
          this.triggerHwButtonVisual(hit.btn)
          this.onHardwareButton?.(hit.btn)
        } else {
          this.onClickConsole?.()
        }
      } else if (hit.hitType === 'rack-cart' && hit.gameId) {
        this.onSelectCartridge?.(hit.gameId, 'rack')
      } else if (hit.hitType === 'cartridge' && hit.gameId) {
        this.onSelectCartridge?.(hit.gameId, 'case-cart')
      } else if (hit.hitType === 'case') {
        this.onClickCase?.()
      } else if (hit.hitType === 'console') {
        if (!this.isPlayMode) {
          this.onClickConsole?.()
        }
      }
    }
    this._onPointerMove = (e) => {
      const rect = dom.getBoundingClientRect()
      this.pointer.x = ((e.clientX - rect.left) / rect.width) * 2 - 1
      this.pointer.y = -((e.clientY - rect.top) / rect.height) * 2 + 1
      this.raycaster.setFromCamera(this.pointer, this.camera)
      const hits = this.raycaster.intersectObjects(this.interactables, false)
      if (this.isPlayMode) {
        dom.style.cursor = hits.length && hits[0].object.userData?.hitType === 'hw-btn' ? 'pointer' : 'default'
      } else {
        dom.style.cursor = hits.length ? 'pointer' : 'grab'
      }
    }

    dom.addEventListener('pointerdown', this._onPointerDown)
    dom.addEventListener('pointerup', this._onPointerUp)
    dom.addEventListener('pointermove', this._onPointerMove)
  }

  _loop() {
    if (this.disposed) return
    requestAnimationFrame(() => this._loop())

    const dt = Math.min(0.05, this.clock.getDelta())
    const elapsed = this.clock.getElapsedTime()

    // Smooth clamshell hinge: 0 (closed) -> 0.84 (~151° desk open) -> 1.0 (180° flat unfold!)
    this.lidOpenCurrent += (this.lidOpenTarget - this.lidOpenCurrent) * Math.min(1, dt * 6.5)
    this.lidPivot.rotation.x = -this.lidOpenCurrent * Math.PI

    // Smooth 3DS game case hinge
    this.caseOpenCurrent += (this.caseOpenTarget - this.caseOpenCurrent) * Math.min(1, dt * 6.5)
    this.caseLidPivot.rotation.z = this.caseOpenCurrent * 2.32

    // Smooth slot dust cover flap
    this.slotFlapCurrent += (this.slotFlapTarget - this.slotFlapCurrent) * Math.min(1, dt * 10)
    this.slotFlapPivot.rotation.x = this.slotFlapCurrent * 1.48

    // Tactile 3D hardware button spring depression
    this.hwButtonPress.forEach((val, key) => {
      if (val > 0.001) {
        const next = Math.max(0, val - dt * 6.5)
        this.hwButtonPress.set(key, next)
        const mesh = this.hwButtonMeshes.get(key)
        if (mesh) {
          mesh.position.y = mesh.userData.restY - Math.sin(next * Math.PI) * 0.028
        }
      }
    })

    if (this.powerLedMat) {
      this.powerLedMat.emissiveIntensity = 1.9 + Math.sin(elapsed * 2.2) * 0.35
    }

    this.cartridgeMeshMap.forEach((mesh, id) => {
      const isSelected = id === this.activeCaseGame?.id
      const targetY = (mesh.userData.baseY || 0.72) + (isSelected ? 0.16 : 0)
      mesh.position.y += (targetY - mesh.position.y) * Math.min(1, dt * 8)
    })

    this._updateCartridgeAnimation(dt, elapsed)

    if (this.camLerp) {
      this.camLerp.t = Math.min(1, this.camLerp.t + dt / this.camLerp.dur)
      const e = easeInOutCubic(this.camLerp.t)
      this.camera.position.lerpVectors(this.camLerp.startPos, this.camLerp.endPos, e)
      this.controls.target.lerpVectors(this.camLerp.startTarget, this.camLerp.endTarget, e)
      this.camera.lookAt(this.controls.target)
      if (this.camLerp.t >= 1) this.camLerp = null
    } else if (this.autoOrbitInspect) {
      const r = 5.4
      const angle = elapsed * 0.45
      this.camera.position.x = -0.95 + Math.sin(angle) * r
      this.camera.position.z = 0.35 + Math.cos(angle) * r
      this.camera.position.y = 3.6 + Math.sin(elapsed * 0.7) * 0.35
      this.controls.target.set(-0.95, 0.45, 0.35)
    }

    if (this.controls.enabled) {
      this.controls.update()
    } else {
      this.camera.lookAt(this.controls.target)
    }

    this._syncCSS3DScreens()
    this.renderer.render(this.scene, this.camera)
    this.cssRenderer.render(this.cssScene, this.camera)
  }

  dispose() {
    this.disposed = true
    window.removeEventListener('resize', this._onResize)
    if (this.renderer?.domElement) {
      const dom = this.renderer.domElement
      dom.removeEventListener('pointerdown', this._onPointerDown)
      dom.removeEventListener('pointerup', this._onPointerUp)
      dom.removeEventListener('pointermove', this._onPointerMove)
      dom.remove()
    }
    this.cssRenderer?.domElement?.remove()
    this.controls?.dispose()
    this.renderer?.dispose()
  }
}
