<template>
  <component :is="runtimeComponent" v-if="runtimeComponent" ref="componentRef" :scene="scene" />
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import type { Component } from 'vue'
import type { CustomSceneRecord } from '@shared/ipc/customScene.types'
import BilibiliLoginRunForm from './bilibili/BilibiliLoginRunForm.vue'
import type { RegisterSceneRunForm, SceneRunFormController } from './types'

const props = defineProps<{
  scene: CustomSceneRecord
  register: RegisterSceneRunForm
}>()

const componentRef = ref<SceneRunFormController>()
const runtimeComponents: Record<string, Component> = {
  'bilibili.login': BilibiliLoginRunForm
}
const runtimeComponent = computed(() => runtimeComponents[props.scene.id])

const controller: SceneRunFormController = {
  async validate() {
    await componentRef.value?.validate()
  },
  getRuntimeParameters() {
    return componentRef.value?.getRuntimeParameters() || {}
  },
  reset() {
    componentRef.value?.reset()
  }
}

const registerController = async () => {
  props.register(null)
  if (!runtimeComponent.value) return
  await nextTick()
  props.register(controller)
}

onMounted(registerController)
watch(() => props.scene.id, registerController)
onBeforeUnmount(() => props.register(null))
</script>
