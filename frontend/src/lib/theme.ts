import { computed, ref, watch } from 'vue'
import { darkTheme, type GlobalThemeOverrides } from 'naive-ui'

export type ThemeId = 'lavender' | 'ocean' | 'mint' | 'sand' | 'classic'

export interface ThemePreview {
  canvas: string
  bar: string
  tabActive: string
  surface: string
  accent: string
  textColor: string
}

export interface ThemeMeta {
  id: ThemeId
  nameZh: string
  nameEn: string
  isDark: boolean
  preview: ThemePreview
}

export const THEME_LIST: readonly ThemeMeta[] = [
  {
    id: 'lavender',
    nameZh: '薰衣草',
    nameEn: 'Lavender',
    isDark: false,
    preview: {
      canvas: '#eeeaf5',
      bar: '#f1eef6',
      tabActive: '#e4ddf0',
      surface: '#faf9fc',
      accent: '#554570',
      textColor: '#231d30',
    },
  },
  {
    id: 'ocean',
    nameZh: '碧海',
    nameEn: 'Ocean',
    isDark: false,
    preview: {
      canvas: '#eaf0f6',
      bar: '#eef3f8',
      tabActive: '#dde8f3',
      surface: '#f9fbfd',
      accent: '#35587a',
      textColor: '#1a2736',
    },
  },
  {
    id: 'mint',
    nameZh: '薄荷',
    nameEn: 'Mint',
    isDark: false,
    preview: {
      canvas: '#e6f0e9',
      bar: '#e9f2ec',
      tabActive: '#d9e8de',
      surface: '#f7fbf8',
      accent: '#2d6a4f',
      textColor: '#182b22',
    },
  },
  {
    id: 'sand',
    nameZh: '沙滩',
    nameEn: 'Sand',
    isDark: false,
    preview: {
      canvas: '#f2ebd0',
      bar: '#f4ecd2',
      tabActive: '#e8dec0',
      surface: '#fcf9ed',
      accent: '#1f513b',
      textColor: '#25241b',
    },
  },
  {
    id: 'classic',
    nameZh: '经典',
    nameEn: 'Classic',
    isDark: true,
    preview: {
      canvas: '#141414',
      bar: '#252525',
      tabActive: '#363636',
      surface: '#252525',
      accent: '#4b8df8',
      textColor: '#e6e6e6',
    },
  },
]

const THEME_SET = new Set<string>(THEME_LIST.map((t) => t.id))
const STORAGE_KEY = 'fernlens.theme'

function readInitialTheme(): ThemeId {
  try {
    const saved = localStorage.getItem(STORAGE_KEY) || ''
    if (THEME_SET.has(saved)) return saved as ThemeId
    if (saved === 'lightroom') return 'classic'
  } catch { /* ignore */ }
  return 'sand'
}

export const themeId = ref<ThemeId>(readInitialTheme())

export const currentThemeMeta = computed<ThemeMeta>(
  () => THEME_LIST.find((t) => t.id === themeId.value) ?? THEME_LIST[3],
)

export const isDarkTheme = computed<boolean>(() => currentThemeMeta.value.isDark)

function syncDomTheme(): void {
  if (typeof document === 'undefined') return
  document.documentElement.dataset.theme = themeId.value
  document.documentElement.dataset.themeTone = isDarkTheme.value ? 'dark' : 'light'
}

export function setTheme(id: ThemeId): void {
  if (!THEME_SET.has(id)) return
  themeId.value = id
  try {
    localStorage.setItem(STORAGE_KEY, id)
  } catch { /* ignore */ }
  syncDomTheme()
}

export function applyTheme(id: ThemeId | 'lightroom'): void {
  setTheme(id === 'lightroom' ? 'classic' : id)
}

syncDomTheme()
watch(themeId, () => syncDomTheme())

export const naiveTheme = computed(() => (isDarkTheme.value ? darkTheme : null))

const UI_FONT = '-apple-system, BlinkMacSystemFont, "SF Pro Text", "Segoe UI", "PingFang SC", "Noto Sans SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif'

export const naiveThemeOverrides = computed<GlobalThemeOverrides>(() => {
  const id = themeId.value

  if (id === 'lavender') {
    return {
      common: {
        primaryColor: '#554570',
        primaryColorHover: '#433659',
        primaryColorPressed: '#372c4a',
        bodyColor: '#f4f1f8',
        cardColor: '#faf9fc',
        modalColor: '#faf9fc',
        popoverColor: '#faf9fc',
        inputColor: '#ffffff',
        textColorBase: '#231d30',
        textColor1: '#231d30',
        textColor2: '#5f5473',
        textColor3: '#6f6484',
        borderColor: 'rgba(52, 40, 74, 0.14)',
        dividerColor: 'rgba(52, 40, 74, 0.09)',
        borderRadius: '6px',
        fontFamily: UI_FONT,
      },
    }
  }

  if (id === 'ocean') {
    return {
      common: {
        primaryColor: '#35587a',
        primaryColorHover: '#294663',
        primaryColorPressed: '#203850',
        bodyColor: '#f1f5f9',
        cardColor: '#f9fbfd',
        modalColor: '#f9fbfd',
        popoverColor: '#f9fbfd',
        inputColor: '#ffffff',
        textColorBase: '#1a2736',
        textColor1: '#1a2736',
        textColor2: '#51667c',
        textColor3: '#5c738a',
        borderColor: 'rgba(30, 52, 74, 0.14)',
        dividerColor: 'rgba(30, 52, 74, 0.09)',
        borderRadius: '6px',
        fontFamily: UI_FONT,
      },
    }
  }

  if (id === 'mint') {
    return {
      common: {
        primaryColor: '#2d6a4f',
        primaryColorHover: '#21513c',
        primaryColorPressed: '#193f2e',
        bodyColor: '#eef5f0',
        cardColor: '#f7fbf8',
        modalColor: '#f7fbf8',
        popoverColor: '#f7fbf8',
        inputColor: '#fcfffd',
        textColorBase: '#182b22',
        textColor1: '#182b22',
        textColor2: '#486355',
        textColor3: '#587566',
        borderColor: 'rgba(24, 58, 42, 0.15)',
        dividerColor: 'rgba(24, 58, 42, 0.09)',
        borderRadius: '6px',
        fontFamily: UI_FONT,
      },
    }
  }

  if (id === 'classic') {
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
        borderRadius: '6px',
        fontFamily: UI_FONT,
      },
    }
  }

  // 'sand' (浅黄色背景 + 深绿色主按钮与强调色)
  return {
    common: {
      primaryColor: '#1f513b',
      primaryColorHover: '#163d2c',
      primaryColorPressed: '#102e21',
      bodyColor: '#f7f1db',
      cardColor: '#fcf9ed',
      modalColor: '#fcf9ed',
      popoverColor: '#fcf9ed',
      inputColor: '#fffdf5',
      textColorBase: '#25241b',
      textColor1: '#25241b',
      textColor2: '#5c5742',
      textColor3: '#6f6a54',
      borderColor: 'rgba(58, 52, 28, 0.16)',
      dividerColor: 'rgba(58, 52, 28, 0.10)',
      borderRadius: '6px',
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
    case 'lavender':
      return {
        viewportBg: '#eeeaf5',
        cardBg: '#faf9fc',
        wellBg: '#f2eff8',
        gridLine: 'rgba(52, 40, 74, 0.09)',
        axisLine: 'rgba(52, 40, 74, 0.24)',
        curveBorder: 'rgba(52, 40, 74, 0.15)',
        text: '#231d30',
        muted: '#5f5473',
        accent: '#554570',
        wheelBg: '#f2eff8',
        wheelBorder: 'rgba(52, 40, 74, 0.22)',
      }
    case 'ocean':
      return {
        viewportBg: '#eaf0f6',
        cardBg: '#f9fbfd',
        wellBg: '#eef3f8',
        gridLine: 'rgba(30, 52, 74, 0.09)',
        axisLine: 'rgba(30, 52, 74, 0.24)',
        curveBorder: 'rgba(30, 52, 74, 0.15)',
        text: '#1a2736',
        muted: '#51667c',
        accent: '#35587a',
        wheelBg: '#eef3f8',
        wheelBorder: 'rgba(30, 52, 74, 0.22)',
      }
    case 'mint':
      return {
        viewportBg: '#e6f0e9',
        cardBg: '#f7fbf8',
        wellBg: '#ebf3ed',
        gridLine: 'rgba(24, 58, 42, 0.09)',
        axisLine: 'rgba(24, 58, 42, 0.24)',
        curveBorder: 'rgba(24, 58, 42, 0.15)',
        text: '#182b22',
        muted: '#486355',
        accent: '#2d6a4f',
        wheelBg: '#ebf3ed',
        wheelBorder: 'rgba(24, 58, 42, 0.22)',
      }
    case 'classic':
      return {
        viewportBg: '#141414',
        cardBg: '#252525',
        wellBg: '#1c1c1c',
        gridLine: 'rgba(255, 255, 255, 0.08)',
        axisLine: 'rgba(255, 255, 255, 0.22)',
        curveBorder: 'rgba(255, 255, 255, 0.18)',
        text: '#e6e6e6',
        muted: '#808080',
        accent: '#4b8df8',
        wheelBg: '#2b2b2b',
        wheelBorder: 'rgba(255, 255, 255, 0.18)',
      }
    case 'sand':
    default:
      return {
        viewportBg: '#f2ebd0',
        cardBg: '#fcf9ed',
        wellBg: '#f4edd4',
        gridLine: 'rgba(58, 52, 28, 0.10)',
        axisLine: 'rgba(58, 52, 28, 0.24)',
        curveBorder: 'rgba(58, 52, 28, 0.16)',
        text: '#25241b',
        muted: '#5c5742',
        accent: '#1f513b',
        wheelBg: '#f4edd4',
        wheelBorder: 'rgba(58, 52, 28, 0.22)',
      }
  }
}
