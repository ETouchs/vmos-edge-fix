/** 运行面板中的场景专属表单必须实现的最小控制协议。 */
export interface SceneRunFormController {
  validate(): Promise<void>
  getRuntimeParameters(): Record<string, unknown>
  reset(): void
}

export type RegisterSceneRunForm = (controller: SceneRunFormController | null) => void
