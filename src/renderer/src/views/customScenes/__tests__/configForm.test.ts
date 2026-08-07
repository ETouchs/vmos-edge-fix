import yaml from 'js-yaml'
import { describe, expect, test } from 'vitest'
import type { SceneConfigFormManifest } from '@shared/ipc/customScene.types'
import { prepareConfigForm, serializeConfigForm, validateConfigForm } from '../configForm'

const form: SceneConfigFormManifest = {
  schemaVersion: 1,
  groups: [
    {
      id: 'execution',
      label: '执行',
      description: '',
      fields: [
        {
          path: 'execution.dry_run',
          label: '试运行',
          description: '',
          type: 'boolean',
          widget: 'switch',
          nullable: false,
          minimum: null,
          maximum: null,
          step: null,
          unit: '',
          placeholder: '',
          options: []
        },
        {
          path: 'execution.random_seed',
          label: '随机种子',
          description: '',
          type: 'integer',
          widget: 'number',
          nullable: true,
          minimum: null,
          maximum: null,
          step: 1,
          unit: '',
          placeholder: '',
          options: []
        },
        {
          path: 'execution.retry_interval_range',
          label: '重试区间',
          description: '',
          type: 'number_range',
          widget: 'number_range',
          nullable: false,
          minimum: null,
          maximum: null,
          step: 0.1,
          unit: '秒',
          placeholder: '',
          options: []
        }
      ]
    },
    {
      id: 'model',
      label: '模型',
      description: '',
      fields: [
        {
          path: 'model.api_key',
          label: 'API Key',
          description: '',
          type: 'string',
          widget: 'password',
          nullable: false,
          minimum: null,
          maximum: null,
          step: null,
          unit: '',
          placeholder: '',
          options: []
        },
        {
          path: 'model.level',
          label: '级别',
          description: '',
          type: 'string',
          widget: 'select',
          nullable: false,
          minimum: null,
          maximum: null,
          step: null,
          unit: '',
          placeholder: '',
          options: [
            { label: 'DEBUG', value: 'DEBUG' },
            { label: 'INFO', value: 'INFO' }
          ]
        }
      ]
    }
  ]
}

const template = `execution:\n  dry_run: false\n  random_seed: null\n  retry_interval_range: "1,2"\nmodel:\n  api_key: ""\n  level: DEBUG\n`

describe('场景配置表单转换', () => {
  test('固定字段和特殊值可以稳定往返 YAML', () => {
    const prepared = prepareConfigForm({
      currentContent: template,
      templateContent: template,
      form
    })
    expect(prepared.issues).toEqual([])
    expect(validateConfigForm(prepared.values, form)).toEqual([])
    expect(yaml.load(serializeConfigForm(prepared.values, form))).toEqual(yaml.load(template))
  })

  test('升级时保留兼容旧值并使用新版默认值补齐缺失字段', () => {
    const oldConfig = `execution:\n  dry_run: true\n  random_seed: 7\n  retry_interval_range: "2,3"\nmodel:\n  api_key: secret\n  legacy: true\n`
    const prepared = prepareConfigForm({
      currentContent: oldConfig,
      templateContent: template,
      pendingContent: template,
      form
    })
    expect(prepared.values['execution.dry_run']).toBe(true)
    expect(prepared.values['model.api_key']).toBe('secret')
    expect(prepared.values['model.level']).toBe('DEBUG')
    expect(prepared.requiresNormalization).toBe(true)
    expect(prepared.issues.join('\n')).toContain('缺少字段 model.level')
    expect(prepared.issues.join('\n')).toContain('model.legacy')
  })

  test('损坏 YAML 会阻止编辑并使用模板生成安全预览', () => {
    const prepared = prepareConfigForm({
      currentContent: 'execution: [',
      templateContent: template,
      form
    })
    expect(prepared.editingBlocked).toBe(true)
    expect(prepared.values['execution.dry_run']).toBe(false)
    expect(prepared.issues[0]).toContain('不是合法 YAML')
  })
})
