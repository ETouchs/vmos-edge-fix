import { describe, expect, it } from 'vitest'
import type { Proxy } from '@shared/ipc/data.types'
import { ProxyUsageManager } from '../ProxyUsageManager'

const createManagerWithoutDatabase = () => Object.create(ProxyUsageManager.prototype) as any

describe('ProxyUsageManager proxy_get matching', () => {
  it('matches the last roleless SS node and ignores its runtime account', () => {
    const manager = createManagerWithoutDatabase()
    const proxy = {
      id: 'proxy-exit',
      protocol: 'ss',
      host: 'exit.example.com',
      port: 10021,
      rawLink: JSON.stringify({
        type: 'ss',
        server: 'exit.example.com',
        port: 10021,
        cipher: 'aes-128-gcm',
        password: 'proxy-password'
      })
    } as Proxy
    const config = {
      enabled: true,
      nodes: [
        {
          ip: proxy.host,
          port: proxy.port,
          proxyName: 'shadowsocks',
          account: 'runtime-generated-account',
          cipher: 'aes-128-gcm',
          password: 'proxy-password'
        }
      ]
    }

    expect(manager.getProxiesFromConfig(config, [proxy], new Map())).toEqual([proxy])
  })

  it('uses the last node as the exit for a roleless proxy chain', () => {
    const manager = createManagerWithoutDatabase()
    const transferProxy = {
      id: 'proxy-transfer',
      protocol: 'socks5',
      host: 'transfer.example.com',
      port: 1080
    } as Proxy
    const exitProxy = {
      id: 'proxy-exit',
      protocol: 'socks5',
      host: 'exit.example.com',
      port: 1080
    } as Proxy
    const config = {
      enabled: true,
      nodes: [
        { ip: transferProxy.host, port: transferProxy.port, proxyName: transferProxy.protocol },
        { ip: exitProxy.host, port: exitProxy.port, proxyName: exitProxy.protocol }
      ]
    }

    expect(manager.getProxiesFromConfig(config, [transferProxy, exitProxy], new Map())).toEqual([
      exitProxy
    ])
  })

  it('does not treat an explicitly marked transit node as the exit', () => {
    const manager = createManagerWithoutDatabase()
    const transferProxy = {
      id: 'proxy-transfer',
      protocol: 'socks5',
      host: 'transfer.example.com',
      port: 1080
    } as Proxy
    const config = {
      enabled: true,
      nodes: [
        {
          role: 'transit',
          ip: transferProxy.host,
          port: transferProxy.port,
          proxyName: transferProxy.protocol
        }
      ]
    }

    expect(manager.getProxiesFromConfig(config, [transferProxy], new Map())).toEqual([])
  })
})
