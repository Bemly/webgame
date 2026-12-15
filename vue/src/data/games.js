/**
 * Aggregated WebGame Catalog + Built-in 3DS System Applets
 * Matches both local start_hub.py and GitHub Pages (https://game.bemly.moe)
 */

export const GAMES = [
  {
    id: 'minecraft',
    title: 'Minecraft: New Nintendo 3DS Edition',
    shortTitle: 'Minecraft',
    subtitle: 'Mojang / Eaglercraft 26.2 Web',
    cartCode: 'LNA-KTR-BD3E-USA',
    rating: 'E10+',
    genre: '沙盒冒险',
    engine: 'Eaglercraft WASM · .xip',
    size: '53.6 MiB',
    cover: './art/minecraft.png',
    accent: '#58b032',
    bannerTheme: 'minecraft',
    launchPath: '/games/eaglercraft/',
    description: '经典的方块沙盒世界，基于 Eaglercraft 26.2 单包 .xip + Service Worker 离线资源层，打开浏览器即可畅玩。',
    controls: 'WASD 移动 · 鼠标视角 · E 背包 · 空格跳跃',
  },
  {
    id: 'blacksouls1',
    title: 'BLACK SOULS',
    shortTitle: 'BLACK SOULS',
    subtitle: 'Eeny, meeny, miny, moe? · URGE WASM',
    cartCode: 'LNA-CTR-BS01-JPN',
    rating: 'CERO D',
    genre: '暗黑童话 RPG',
    engine: 'RGSS / URGE WASM · .xip',
    size: '107.4 MiB',
    cover: './art/blacksouls1.png',
    accent: '#a8293b',
    bannerTheme: 'blacksouls1',
    launchPath: '/games/blacksouls/bs1/index.html',
    description: '迷雾笼罩的暗黑童话世界。1 代完整 Web 移植版，内置 1418 个压缩资源条目与 16 槽本地存档隔离。',
    controls: '方向键移动 · Z/Enter 确认 · X/Esc 取消与菜单',
  },
  {
    id: 'blacksouls2',
    title: 'BLACK SOULS II',
    shortTitle: 'BLACK SOULS II',
    subtitle: 'Eeny, meeny, miny, moe? · URGE WASM',
    cartCode: 'LNA-CTR-BS02-JPN',
    rating: 'CERO D',
    genre: '暗黑爱丽丝 RPG',
    engine: 'RGSS / URGE WASM · .xip',
    size: '323.7 MiB',
    cover: './art/blacksouls2.png',
    accent: '#7a2263',
    bannerTheme: 'blacksouls2',
    launchPath: '/games/blacksouls/bs2/index.html',
    description: '坠入疯狂的不可思议之国。2 代完整 Web 移植版，收录 3596 个资源条目，共用 Brotli 引擎与独立 16 槽存档。',
    controls: '方向键移动 · Z/Enter 确认 · X/Esc 取消与菜单',
  },
  {
    id: 'queens-casino',
    title: 'Queens Casino',
    shortTitle: 'Queens Casino',
    subtitle: 'Queens Studio · v1.4.0 Web Port',
    cartCode: 'LNA-CTR-QCSN-JPN',
    rating: 'CERO C',
    genre: '桌面娱乐',
    engine: 'Vue 3 + Vuex · queen.xip',
    size: '59.5 MiB',
    cover: './art/queens_casino.png',
    accent: '#c98a2c',
    bannerTheme: 'casino',
    launchPath: '/games/queens-casino/',
    description: '华丽的皇家主题赌场桌面游戏，纯前端移植，内置 6 槽本地存档持久化、成就提示与移动端适配壳层。',
    controls: '鼠标左键 / 触屏点击操作 · 右键/长按返回',
  },
  {
    id: 'tenmao1',
    title: '転性魔王さまは勇者に勝てない！',
    shortTitle: '転性魔王 1',
    subtitle: 'SoftPAL WASM · AI汉化版',
    cartCode: 'LNA-CTR-TM01-JPN',
    rating: 'CERO C',
    genre: '幻想视觉小说',
    engine: 'SoftPAL Rust WASM · tenmao.xip',
    size: '127.0 MiB',
    cover: './art/tenmao1.png',
    accent: '#9b3b8c',
    bannerTheme: 'tenmao1',
    launchPath: '/games/softpal/?pak=tenmao.xip&game=tenmao1',
    description: '基于 Rust SoftPAL 引擎编译至 WebAssembly 的第一作移植版，支持 Range 流式读取与离线存档。',
    controls: '左键 / Enter 推进文本 · 右键呼出菜单 · Ctrl 快进',
  },
  {
    id: 'tenmao2',
    title: '転性魔王さまは勇者に勝てない！2',
    shortTitle: '転性魔王 2',
    subtitle: 'SoftPAL WASM · 续作篇',
    cartCode: 'LNA-CTR-TM02-JPN',
    rating: 'CERO C',
    genre: '幻想视觉小说',
    engine: 'SoftPAL Rust WASM · tenmao2.xip',
    size: '125.1 MiB',
    cover: './art/tenmao2.png',
    accent: '#4b5cc4',
    bannerTheme: 'tenmao2',
    launchPath: '/games/softpal/?pak=tenmao2.xip&game=tenmao2',
    description: '魔王与勇者故事的全新续章，完整封装为 tenmao2.xip 单包，通过统一 SoftPAL WASM 引擎即点即玩。',
    controls: '左键 / Enter 推进文本 · 右键呼出菜单 · Ctrl 快进',
  },
]

export const SYSTEM_APPS = [
  {
    id: 'activity-log',
    isSystem: true,
    title: '回忆记录帐',
    shortTitle: '游戏记录',
    subtitle: 'Nintendo 2DS LL 内置软件',
    genre: '系统工具',
    accent: '#3aa86b',
    bannerTheme: 'activity',
    description: '记录你在每款卡带与数字软件上的游玩时长、启动次数与每日柱状图，附带翻页软件图鉴。',
  },
  {
    id: 'system-settings',
    isSystem: true,
    title: '本体设置',
    shortTitle: '系统设置',
    subtitle: 'New Nintendo 2DS LL 设置',
    genre: '系统工具',
    accent: '#5c7a99',
    bannerTheme: 'settings',
    description: '切换主菜单主题、调节 3DS 音效与背景音乐、测试麦克风吹气旋转与自定义各游戏服务地址。',
  },
]

export function getGameLaunchUrl(game, customOverrides = {}) {
  if (!game || game.isSystem) return null
  if (customOverrides && customOverrides[game.id]) {
    return customOverrides[game.id]
  }
  if (typeof game.launchUrlBuilder === 'function') {
    return game.launchUrlBuilder()
  }
  return game.launchPath || null
}

export function getItemById(id) {
  return GAMES.find((g) => g.id === id) || SYSTEM_APPS.find((a) => a.id === id) || null
}
