import { createI18n } from 'vue-i18n'
import zhCN from './zh-CN'
import zhTW from './zh-TW'
import enUS from './en-US'

// fix 版本固定使用简体中文，并覆盖旧版本遗留的语言选择。
const defaultLocale = 'zh-CN'
localStorage.setItem('app-language', defaultLocale)

const i18n = createI18n({
  legacy: false, // 使用 Composition API 模式
  locale: defaultLocale,
  fallbackLocale: 'zh-CN',
  globalInjection: true, // 允许在模板中直接使用 $t
  messages: {
    'zh-CN': zhCN,
    'zh-TW': zhTW,
    'en-US': enUS
  }
})

// 导出封装的 t 函数，用于非组件环境
export const t = (key: string, ...args: any[]) => {
  // @ts-ignore: 忽略类型检查以支持灵活调用
  return i18n.global.t(key, ...args)
}

export default i18n
