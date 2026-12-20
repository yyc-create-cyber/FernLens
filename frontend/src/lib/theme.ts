import { computed, ref, watch } from 'vue'
import { darkTheme, type GlobalThemeOverrides } from 'naive-ui'

export type ThemeFamily =
  | 'glass'
  | 'art'
  | 'solarized'
  | 'tokyo-night'
  | 'dream'
  | 'lightroom'

export type ThemeMode = 'dark' | 'light'

export type ThemeId =
  | 'glass-dark'
  | 'glass-light'
  | 'art'
  | 'solarized-dark'
  | 'solarized-light'
  | 'tokyo-night-dark'
  | 'tokyo-night-light'
  | 'dream-dark'
  | 'dream-light'
  | 'lightroom'

export interface ThemeMeta {
  family: ThemeFamily
  /** 主题显示名（所有主题统一保留原英文名，不做中文翻译） */
  name: string
  supportsModes: boolean
  fixedMode?: ThemeMode
  glass: boolean
  preview: Record<ThemeMode, { canvas: string; bar: string; accent: string; textColor: string; blur: boolean }>
}

export const THEME_LIST: readonly ThemeMeta[] = [
  {
    family: 'glass',
    name: 'Glass',
    supportsModes: true,
    glass: true,
    preview: {
      dark:  { canvas: '#000000', bar: 'rgba(12, 34, 78, 0.88)', accent: '#60a5fa', textColor: '#ffffff', blur: true },
      light: { canvas: '#ffffff', bar: 'rgba(195, 228, 255, 0.85)', accent: '#2563eb', textColor: '#0a0f1c', blur: true },
    },
  },
  {
    family: 'art',
    name: 'Artisan Ochre',
    supportsModes: false,
    fixedMode: 'light',
    glass: false,
    preview: {
      light: { canvas: '#ebd5b3', bar: '#e2c596', accent: '#8b4513', textColor: '#16110b', blur: false },
      dark:  { canvas: '#ebd5b3', bar: '#e2c596', accent: '#8b4513', textColor: '#16110b', blur: false },
    },
  },
  {
    family: 'solarized',
    name: 'Solarized',
    supportsModes: true,
    glass: false,
    preview: {
      dark:  { canvas: '#002b36', bar: '#073642', accent: '#2aa198', textColor: '#eee8d5', blur: false },
      light: { canvas: '#fdf6e3', bar: '#eee8d5', accent: '#268bd2', textColor: '#073642', blur: false },
    },
  },
  {
    family: 'tokyo-night',
    name: 'Tokyo Night',
    supportsModes: true,
    glass: false,
    preview: {
      dark:  { canvas: '#1a1b26', bar: '#24283b', accent: '#7aa2f7', textColor: '#c0caf5', blur: false },
      light: { canvas: '#e1e2e7', bar: '#d5d6db', accent: '#2e7de9', textColor: '#343b58', blur: false },
    },
  },
  {
    family: 'dream',
    name: 'Dream',
    supportsModes: true,
    glass: true,
    preview: {
      dark:  { canvas: '#111026', bar: 'rgba(42, 30, 74, 0.86)', accent: '#f472b6', textColor: '#f8f4ff', blur: true },
      light: { canvas: '#fdf4fb', bar: 'rgba(226, 232, 255, 0.86)', accent: '#ec4899', textColor: '#1e1633', blur: true },
    },
  },
  {
    family: 'lightroom',
    name: 'Lightroom',
    supportsModes: false,
    fixedMode: 'dark',
    glass: false,
    preview: {
      dark:  { canvas: '#181818', bar: '#252525', accent: '#4b8df8', textColor: '#e6e6e6', blur: false },
      light: { canvas: '#181818', bar: '#252525', accent: '#4b8df8', textColor: '#e6e6e6', blur: false },
    },
  },
]

const FAMILY_SET = new Set<string>(THEME_LIST.map((t) => t.family))
const FAMILY_STORAGE_KEY = 'fernlens.theme'
const MODE_STORAGE_KEY = 'fernlens.theme-mode'

function readInitialFamily(): ThemeFamily {
  try {
    const saved = localStorage.getItem(FAMILY_STORAGE_KEY) || ''
    if (FAMILY_SET.has(saved)) return saved as ThemeFamily
    if (saved === 'light' || saved === 'dark' || saved.startsWith('glass')) return 'glass'
    if (saved.startsWith('solarized')) return 'solarized'
    if (saved.startsWith('tokyo-night')) return 'tokyo-night'
    if (saved.startsWith('dream')) return 'dream'
  } catch { /* ignore */ }
  return 'glass'
}

function readInitialMode(): ThemeMode {
  try {
    const saved = localStorage.getItem(FAMILY_STORAGE_KEY) || ''
    if (saved === 'light') return 'light'
    if (saved === 'dark') return 'dark'
    const savedMode = localStorage.getItem(MODE_STORAGE_KEY)
    if (savedMode === 'light' || savedMode === 'dark') return savedMode
    if (saved.endsWith('-light')) return 'light'
  } catch { /* ignore */ }
  return 'dark'
}

export const themeFamily = ref<ThemeFamily>(readInitialFamily())
export const themeMode = ref<ThemeMode>(readInitialMode())

export const currentThemeMeta = computed<ThemeMeta>(
  () => THEME_LIST.find((t) => t.family === themeFamily.value) ?? THEME_LIST[0],
)

export const supportsModeSwitch = computed<boolean>(() => currentThemeMeta.value.supportsModes)

export const effectiveMode = computed<ThemeMode>(() =>
  currentThemeMeta.value.supportsModes
    ? themeMode.value
    : (currentThemeMeta.value.fixedMode ?? 'dark'),
)

export const isGlassTheme = computed<boolean>(() => currentThemeMeta.value.glass)

export const themeId = computed<ThemeId>(() => {
  const f = themeFamily.value
  if (f === 'glass') return effectiveMode.value === 'light' ? 'glass-light' : 'glass-dark'
  if (f === 'solarized') return effectiveMode.value === 'light' ? 'solarized-light' : 'solarized-dark'
  if (f === 'tokyo-night') return effectiveMode.value === 'light' ? 'tokyo-night-light' : 'tokyo-night-dark'
  if (f === 'dream') return effectiveMode.value === 'light' ? 'dream-light' : 'dream-dark'
  return f
})

function syncDomTheme(): void {
  if (typeof document === 'undefined') return
  document.documentElement.dataset.theme = themeId.value
  document.documentElement.dataset.themeFamily = themeFamily.value
  document.documentElement.dataset.themeMode = effectiveMode.value
}

export function setThemeFamily(family: ThemeFamily): void {
  if (!FAMILY_SET.has(family)) return
  themeFamily.value = family
  try {
    localStorage.setItem(FAMILY_STORAGE_KEY, family)
  } catch { /* ignore */ }
  syncDomTheme()
}

export function setThemeMode(mode: ThemeMode): void {
  if (!currentThemeMeta.value.supportsModes) return
  themeMode.value = mode
  try {
    localStorage.setItem(MODE_STORAGE_KEY, mode)
  } catch { /* ignore */ }
  syncDomTheme()
}

/** 兼容旧调用：支持直接传入 ThemeFamily 或完整 ThemeId（如 'solarized-light'、'light'、'dark'）。 */
export function applyTheme(id: ThemeFamily | ThemeId | 'light' | 'dark'): void {
  if (id === 'glass-dark' || id === 'glass-light' || id === 'dark' || id === 'light') {
    themeFamily.value = 'glass'
    themeMode.value = (id === 'glass-light' || id === 'light') ? 'light' : 'dark'
  } else if (id === 'solarized-dark' || id === 'solarized-light') {
    themeFamily.value = 'solarized'
    themeMode.value = id === 'solarized-light' ? 'light' : 'dark'
  } else if (id === 'tokyo-night-dark' || id === 'tokyo-night-light') {
    themeFamily.value = 'tokyo-night'
    themeMode.value = id === 'tokyo-night-light' ? 'light' : 'dark'
  } else if (id === 'dream-dark' || id === 'dream-light') {
    themeFamily.value = 'dream'
    themeMode.value = id === 'dream-light' ? 'light' : 'dark'
  } else if (FAMILY_SET.has(id)) {
    themeFamily.value = id as ThemeFamily
  }
  try {
    localStorage.setItem(FAMILY_STORAGE_KEY, themeFamily.value)
    localStorage.setItem(MODE_STORAGE_KEY, themeMode.value)
  } catch { /* ignore */ }
  syncDomTheme()
}

syncDomTheme()
watch([themeFamily, themeMode], () => syncDomTheme())

export const naiveTheme = computed(() => (effectiveMode.value === 'dark' ? darkTheme : null))

const UI_FONT = 'Inter, "Microsoft YaHei UI", "PingFang SC", system-ui, sans-serif'

export const naiveThemeOverrides = computed<GlobalThemeOverrides>(() => {
  const id = themeId.value
  if (id === 'glass-light') {
    return {
      common: {
        primaryColor: '#2563eb',
        primaryColorHover: '#1d4ed8',
        primaryColorPressed: '#1e40af',
        bodyColor: '#ffffff',
        cardColor: 'rgba(236, 246, 255, 0.68)',
        modalColor: 'rgba(236, 246, 255, 0.68)',
        popoverColor: 'rgba(240, 248, 255, 0.74)',
        inputColor: 'rgba(255, 255, 255, 0.66)',
        textColorBase: '#0b1220',
        textColor1: '#0b1220',
        textColor2: '#1f2937',
        textColor3: '#475569',
        borderColor: 'rgba(37, 99, 235, 0.24)',
        dividerColor: 'rgba(37, 99, 235, 0.14)',
        borderRadius: '8px',
        fontFamily: UI_FONT,
      },
    }
  }

  if (id === 'art') {
    return {
      common: {
        primaryColor: '#8b4513',
        primaryColorHover: '#a0522d',
        primaryColorPressed: '#6e340b',
        bodyColor: '#ecd7b4',
        cardColor: '#f5e7ce',
        modalColor: '#f7ead3',
        popoverColor: '#f7ead3',
        inputColor: '#fbf1df',
        textColorBase: '#16110b',
        textColor1: '#16110b',
        textColor2: '#2c2217',
        textColor3: '#5c4b37',
        borderColor: 'rgba(78, 52, 24, 0.26)',
        dividerColor: 'rgba(78, 52, 24, 0.16)',
        borderRadius: '6px',
        fontFamily: 'Georgia, "Noto Serif SC", "Songti SC", "Microsoft YaHei UI", serif',
      },
    }
  }

  if (id === 'solarized-dark') {
    return {
      common: {
        primaryColor: '#2aa198',
        primaryColorHover: '#35bdb2',
        primaryColorPressed: '#1e857d',
        bodyColor: '#002b36',
        cardColor: '#073642',
        modalColor: '#073642',
        popoverColor: '#094150',
        inputColor: '#002b36',
        textColorBase: '#eee8d5',
        textColor1: '#eee8d5',
        textColor2: '#93a1a1',
        textColor3: '#657b83',
        borderColor: '#1b4f5c',
        dividerColor: '#12434f',
        borderRadius: '6px',
        fontFamily: UI_FONT,
      },
    }
  }

  if (id === 'solarized-light') {
    return {
      common: {
        primaryColor: '#268bd2',
        primaryColorHover: '#1d76b5',
        primaryColorPressed: '#165e91',
        bodyColor: '#fdf6e3',
        cardColor: '#eee8d5',
        modalColor: '#fdf6e3',
        popoverColor: '#eee8d5',
        inputColor: '#fdf6e3',
        textColorBase: '#073642',
        textColor1: '#073642',
        textColor2: '#586e75',
        textColor3: '#657b83',
        borderColor: '#cec6b0',
        dividerColor: '#ddd5c0',
        borderRadius: '6px',
        fontFamily: UI_FONT,
      },
    }
  }

  if (id === 'tokyo-night-dark') {
    return {
      common: {
        primaryColor: '#7aa2f7',
        primaryColorHover: '#89b4fa',
        primaryColorPressed: '#5d84db',
        bodyColor: '#1a1b26',
        cardColor: '#1f2335',
        modalColor: '#1f2335',
        popoverColor: '#24283b',
        inputColor: '#16161e',
        textColorBase: '#c0caf5',
        textColor1: '#c0caf5',
        textColor2: '#a9b1d6',
        textColor3: '#565f89',
        borderColor: 'rgba(122, 162, 247, 0.20)',
        dividerColor: 'rgba(122, 162, 247, 0.12)',
        borderRadius: '8px',
        fontFamily: UI_FONT,
      },
    }
  }

  if (id === 'tokyo-night-light') {
    return {
      common: {
        primaryColor: '#2e7de9',
        primaryColorHover: '#1f6bd6',
        primaryColorPressed: '#1857b0',
        bodyColor: '#e1e2e7',
        cardColor: '#e9e9ed',
        modalColor: '#ededf1',
        popoverColor: '#e9e9ed',
        inputColor: '#f5f5f7',
        textColorBase: '#343b58',
        textColor1: '#343b58',
        textColor2: '#4c505e',
        textColor3: '#6c728a',
        borderColor: 'rgba(52, 59, 88, 0.18)',
        dividerColor: 'rgba(52, 59, 88, 0.12)',
        borderRadius: '8px',
        fontFamily: UI_FONT,
      },
    }
  }

  if (id === 'dream-dark') {
    return {
      common: {
        primaryColor: '#f472b6',
        primaryColorHover: '#f9a8d4',
        primaryColorPressed: '#ec4899',
        bodyColor: '#0e0c1f',
        cardColor: 'rgba(30, 24, 62, 0.72)',
        modalColor: 'rgba(30, 24, 62, 0.78)',
        popoverColor: 'rgba(34, 28, 70, 0.84)',
        inputColor: 'rgba(18, 16, 40, 0.72)',
        textColorBase: '#faf5ff',
        textColor1: '#faf5ff',
        textColor2: '#e2d9f8',
        textColor3: '#a599c9',
        borderColor: 'rgba(244, 114, 182, 0.28)',
        dividerColor: 'rgba(125, 211, 252, 0.18)',
        borderRadius: '9px',
        fontFamily: UI_FONT,
      },
    }
  }

  if (id === 'dream-light') {
    return {
      common: {
        primaryColor: '#ec4899',
        primaryColorHover: '#db2777',
        primaryColorPressed: '#be185d',
        bodyColor: '#fdf6fc',
        cardColor: 'rgba(242, 236, 255, 0.72)',
        modalColor: 'rgba(248, 240, 255, 0.80)',
        popoverColor: 'rgba(248, 242, 255, 0.86)',
        inputColor: 'rgba(255, 255, 255, 0.74)',
        textColorBase: '#1e1633',
        textColor1: '#1e1633',
        textColor2: '#3b2c5c',
        textColor3: '#6d5b8e',
        borderColor: 'rgba(236, 72, 153, 0.24)',
        dividerColor: 'rgba(56, 189, 248, 0.22)',
        borderRadius: '9px',
        fontFamily: UI_FONT,
      },
    }
  }

  if (id === 'lightroom') {
    return {
      common: {
        primaryColor: '#4b8df8',
        primaryColorHover: '#6aa1fa',
        primaryColorPressed: '#3474dc',
        bodyColor: '#181818',
        cardColor: '#252525',
        modalColor: '#262626',
        popoverColor: '#2b2b2b',
        inputColor: '#1b1b1b',
        textColorBase: '#e6e6e6',
        textColor1: '#e6e6e6',
        textColor2: '#b8b8b8',
        textColor3: '#808080',
        borderColor: '#3a3a3a',
        dividerColor: '#313131',
        borderRadius: '5px',
        fontFamily: UI_FONT,
      },
    }
  }

  // 'glass-dark': 黑色背景，白色文字，深蓝色毛玻璃侧栏与顶栏
  return {
    common: {
      primaryColor: '#60a5fa',
      primaryColorHover: '#93c5fd',
      primaryColorPressed: '#3b82f6',
      bodyColor: '#000000',
      cardColor: 'rgba(11, 28, 64, 0.66)',
      modalColor: 'rgba(11, 28, 64, 0.66)',
      popoverColor: 'rgba(11, 28, 64, 0.72)',
      inputColor: 'rgba(7, 18, 36, 0.62)',
      textColorBase: '#ffffff',
      textColor1: '#ffffff',
      textColor2: '#e2e8f0',
      textColor3: '#94a3b8',
      borderColor: 'rgba(96, 165, 250, 0.24)',
      dividerColor: 'rgba(96, 165, 250, 0.14)',
      borderRadius: '8px',
      fontFamily: UI_FONT,
    },
  }
})

export interface CanvasThemePalette {
  viewportBg: string
  cardBg: string
  wellBg: string
  gridLine: string
  axisLine: string
  curveBorder: string
  text: string
  muted: string
  accent: string
  wheelBg: string
  wheelBorder: string
}

export function getCanvasPalette(id: ThemeId = themeId.value): CanvasThemePalette {
  switch (id) {
    case 'glass-light':
      return {
        viewportBg: '#ffffff', cardBg: '#f4f9ff', wellBg: '#f0f7ff',
        gridLine: 'rgba(15, 23, 42, 0.08)', axisLine: 'rgba(15, 23, 42, 0.24)',
        curveBorder: 'rgba(37, 99, 235, 0.22)', text: '#0f172a', muted: '#475569',
        accent: '#2563eb', wheelBg: '#eef5ff', wheelBorder: 'rgba(37, 99, 235, 0.30)',
      }
    case 'art':
      return {
        viewportBg: '#ecd7b4', cardBg: '#f5e7ce', wellBg: '#e4caa0',
        gridLine: 'rgba(44, 34, 23, 0.11)', axisLine: 'rgba(44, 34, 23, 0.28)',
        curveBorder: 'rgba(78, 52, 24, 0.26)', text: '#16110b', muted: '#5c4b37',
        accent: '#8b4513', wheelBg: '#e2c598', wheelBorder: 'rgba(78, 52, 24, 0.34)',
      }
    case 'solarized-dark':
      return {
        viewportBg: '#002b36', cardBg: '#073642', wellBg: '#00222b',
        gridLine: 'rgba(147, 161, 161, 0.12)', axisLine: 'rgba(147, 161, 161, 0.28)',
        curveBorder: 'rgba(42, 161, 152, 0.30)', text: '#eee8d5', muted: '#839496',
        accent: '#2aa198', wheelBg: '#073642', wheelBorder: 'rgba(42, 161, 152, 0.36)',
      }
    case 'solarized-light':
      return {
        viewportBg: '#fdf6e3', cardBg: '#eee8d5', wellBg: '#e8e0c9',
        gridLine: 'rgba(88, 110, 117, 0.12)', axisLine: 'rgba(88, 110, 117, 0.28)',
        curveBorder: 'rgba(38, 139, 210, 0.28)', text: '#073642', muted: '#586e75',
        accent: '#268bd2', wheelBg: '#eee8d5', wheelBorder: 'rgba(38, 139, 210, 0.34)',
      }
    case 'tokyo-night-dark':
      return {
        viewportBg: '#1a1b26', cardBg: '#1f2335', wellBg: '#16161e',
        gridLine: 'rgba(192, 202, 245, 0.09)', axisLine: 'rgba(192, 202, 245, 0.24)',
        curveBorder: 'rgba(122, 162, 247, 0.28)', text: '#c0caf5', muted: '#565f89',
        accent: '#7aa2f7', wheelBg: '#24283b', wheelBorder: 'rgba(122, 162, 247, 0.34)',
      }
    case 'tokyo-night-light':
      return {
        viewportBg: '#e1e2e7', cardBg: '#e9e9ed', wellBg: '#d5d6db',
        gridLine: 'rgba(52, 59, 88, 0.10)', axisLine: 'rgba(52, 59, 88, 0.24)',
        curveBorder: 'rgba(46, 125, 233, 0.28)', text: '#343b58', muted: '#6c728a',
        accent: '#2e7de9', wheelBg: '#d5d6db', wheelBorder: 'rgba(46, 125, 233, 0.32)',
      }
    case 'dream-dark':
      return {
        viewportBg: '#0e0c1f', cardBg: '#1b163a', wellBg: '#13102b',
        gridLine: 'rgba(244, 114, 182, 0.12)', axisLine: 'rgba(125, 211, 252, 0.28)',
        curveBorder: 'rgba(244, 114, 182, 0.30)', text: '#faf5ff', muted: '#a599c9',
        accent: '#f472b6', wheelBg: '#211a45', wheelBorder: 'rgba(244, 114, 182, 0.36)',
      }
    case 'dream-light':
      return {
        viewportBg: '#fdf6fc', cardBg: '#f6edfb', wellBg: '#efe4f8',
        gridLine: 'rgba(109, 91, 142, 0.10)', axisLine: 'rgba(236, 72, 153, 0.26)',
        curveBorder: 'rgba(236, 72, 153, 0.26)', text: '#1e1633', muted: '#6d5b8e',
        accent: '#ec4899', wheelBg: '#f2e8fb', wheelBorder: 'rgba(56, 189, 248, 0.36)',
      }
    case 'lightroom':
      return {
        viewportBg: '#181818', cardBg: '#252525', wellBg: '#1c1c1c',
        gridLine: 'rgba(255, 255, 255, 0.08)', axisLine: 'rgba(255, 255, 255, 0.22)',
        curveBorder: 'rgba(255, 255, 255, 0.18)', text: '#e6e6e6', muted: '#808080',
        accent: '#4b8df8', wheelBg: '#2b2b2b', wheelBorder: 'rgba(255, 255, 255, 0.18)',
      }
    default:
      return {
        viewportBg: '#000000', cardBg: '#081226', wellBg: '#050b16',
        gridLine: 'rgba(148, 163, 184, 0.10)', axisLine: 'rgba(148, 163, 184, 0.24)',
        curveBorder: 'rgba(96, 165, 250, 0.24)', text: '#ffffff', muted: '#94a3b8',
        accent: '#60a5fa', wheelBg: '#0b1830', wheelBorder: 'rgba(96, 165, 250, 0.32)',
      }
  }
}
