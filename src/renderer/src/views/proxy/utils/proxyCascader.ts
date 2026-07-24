import type { Group, Proxy } from '@shared/ipc/data.types'

export interface ProxyCascaderOption {
  value: string
  label: string
  disabled?: boolean
  children?: ProxyCascaderOption[]
}

const compareText = (a: string, b: string) =>
  a.localeCompare(b, 'zh-CN', {
    numeric: true,
    sensitivity: 'base'
  })

export const buildProxyCascaderOptions = (
  groups: Group[],
  proxies: Proxy[]
): ProxyCascaderOption[] => {
  const proxyGroups = groups
    .filter((group) => group.type === 'proxy')
    .sort((a, b) => a.sortIndex - b.sortIndex || compareText(a.name, b.name))

  return proxyGroups.map((group) => {
    const children = proxies
      .filter((proxy) => proxy.groupId === group.id)
      .sort((a, b) => compareText(a.name || '', b.name || ''))
      .map((proxy) => ({
        value: proxy.id,
        label: `${proxy.name}(${proxy.host}:${proxy.port})`
      }))

    return {
      value: group.id,
      label: group.name,
      disabled: children.length === 0,
      children
    }
  })
}

export const normalizeProxyCascaderValue = (value: unknown): string =>
  typeof value === 'string' ? value : ''

export const matchesProxyCascaderKeyword = (
  pathLabels: unknown[],
  label: unknown,
  keyword: string
): boolean => {
  const search = keyword.trim().toLocaleLowerCase()
  if (!search) return true
  return [...pathLabels, label]
    .filter(Boolean)
    .some((item) => String(item).toLocaleLowerCase().includes(search))
}
