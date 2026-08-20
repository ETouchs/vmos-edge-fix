export const MACVLAN_PORTS = {
  adb: 5555,
  video: 9999,
  control: 9997,
  audio: 9998
} as const

export const CONFIG_KEYS = {
  IMAGE_STORAGE_PATH: 'image.storagePath',
  SHARED_FOLDER_PATH: 'shared.folder.path',
  SHARED_FOLDER_ENABLED: 'shared.folder.enabled',
  MAX_DISPLAY_SIDE: 'max.display.side',
  PROXY_CHECK_TIMEOUT: 'proxy.check.timeout',
  PROXY_CHECK_API_KEY: 'proxy.check.apiKey',
  PROXY_CHECK_PROVIDER_TYPE: 'proxy.check.providerType',
  PROXY_ENGINE_VISIBLE: 'proxy.engine.visible',
  PROXY_ENGINE_DEFAULT_TYPE: 'proxy.engine.defaultType',
  SCREENSHOT_STORAGE_PATH: 'screenshot.storagePath',
  VIDEO_CODEC_PREFERENCE: 'video.codec.preference',
  RENDER_PREFERENCE: 'render.preference',
  DISABLE_HARDWARE_ACCELERATION: 'disable.hardware.acceleration',
  MAIN_WINDOW_SIZE: 'main.window.size',
  WHEEL_SPEED: 'wheel.speed',
  KEEP_HOVER_MOVE: 'keep.hover.move',
  MINIMIZE_TO_TRAY: 'minimize.to.tray',
  APP_LANGUAGE: 'app.language',
  CLIENT_UPDATE_CACHE: 'client.update.cache',
  CLIENT_UPDATE_IGNORED_VERSION: 'client.update.ignored.version',
  IS_STREAMING: 'is.streaming',
  THEME_MODE: 'theme.mode',
  THEME_COLOR: 'theme.color',
  STREAM_FPS: 'stream.fps',
  STREAM_BITRATE: 'stream.bitrate',
  DEFAULT_VISIBLE_MENUS: 'navigation.defaultVisibleMenus',
  CUSTOM_SCENE_PYTHON_PATH: 'customScene.pythonPath',
  CUSTOM_SCENE_CONCURRENCY: 'customScene.concurrency'
} as const

export type ProxyEngineType = 0 | 1

export const DEFAULT_PROXY_ENGINE_VISIBLE = false
export const DEFAULT_PROXY_ENGINE_TYPE: ProxyEngineType = 1

export const parseProxyEngineVisible = (value?: string): boolean => value === '1'

export const parseProxyEngineType = (value?: string): ProxyEngineType =>
  value === '0' || value === '1' ? (Number(value) as ProxyEngineType) : DEFAULT_PROXY_ENGINE_TYPE

export const NAV_MENU_KEYS = [
  'cloud',
  'host',
  'image',
  'proxy',
  'frp',
  'customScenes',
  'automation',
  'aiAgent'
] as const

export type NavMenuKey = (typeof NAV_MENU_KEYS)[number]

export const DEFAULT_VISIBLE_NAV_MENUS: NavMenuKey[] = ['cloud', 'proxy', 'customScenes']

export const parseVisibleNavMenus = (value?: string): NavMenuKey[] => {
  if (!value) return [...DEFAULT_VISIBLE_NAV_MENUS]

  try {
    const parsed = JSON.parse(value)
    if (!Array.isArray(parsed)) return [...DEFAULT_VISIBLE_NAV_MENUS]

    const selectedMenus = new Set(
      parsed.filter((key): key is NavMenuKey => NAV_MENU_KEYS.includes(key as NavMenuKey))
    )
    return NAV_MENU_KEYS.filter((key) => selectedMenus.has(key))
  } catch {
    return [...DEFAULT_VISIBLE_NAV_MENUS]
  }
}
