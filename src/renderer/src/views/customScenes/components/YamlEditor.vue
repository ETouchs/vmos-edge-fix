<template>
  <div class="yaml-code-editor" :class="{ 'is-readonly': readonly }">
    <pre
      ref="highlightRef"
      class="yaml-highlight"
      aria-hidden="true"
      v-html="highlightedContent"
    ></pre>
    <textarea
      ref="inputRef"
      class="yaml-input"
      :value="modelValue"
      :readonly="readonly"
      :placeholder="placeholder"
      aria-label="YAML 配置编辑器"
      spellcheck="false"
      @input="handleInput"
      @scroll="syncScroll"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'

defineOptions({ name: 'YamlEditor' })

const props = withDefaults(
  defineProps<{
    modelValue: string
    readonly?: boolean
    placeholder?: string
  }>(),
  {
    readonly: false,
    placeholder: ''
  }
)

const emit = defineEmits<{
  'update:modelValue': [value: string]
}>()

const inputRef = ref<HTMLTextAreaElement>()
const highlightRef = ref<HTMLElement>()

const escapeHtml = (value: string) =>
  value.replace(
    /[&<>"']/g,
    (character) =>
      ({
        '&': '&amp;',
        '<': '&lt;',
        '>': '&gt;',
        '"': '&quot;',
        "'": '&#39;'
      })[character] || character
  )

const token = (className: string, value: string) =>
  `<span class="yaml-token-${className}">${escapeHtml(value)}</span>`

const findCommentStart = (line: string) => {
  let quote: 'single' | 'double' | null = null

  for (let index = 0; index < line.length; index += 1) {
    const character = line[index]
    if (quote === 'double') {
      if (character === '\\') index += 1
      else if (character === '"') quote = null
      continue
    }
    if (quote === 'single') {
      if (character === "'") {
        if (line[index + 1] === "'") index += 1
        else quote = null
      }
      continue
    }
    if (character === '"') {
      quote = 'double'
      continue
    }
    if (character === "'") {
      quote = 'single'
      continue
    }
    if (character === '#' && (index === 0 || /\s/.test(line[index - 1]))) return index
  }

  return -1
}

const highlightYamlLine = (line: string) => {
  const commentStart = findCommentStart(line)
  const code = commentStart >= 0 ? line.slice(0, commentStart) : line
  const comment = commentStart >= 0 ? line.slice(commentStart) : ''
  let result = ''
  let index = 0

  while (index < code.length) {
    const rest = code.slice(index)
    const quoted = rest.match(/^(?:"(?:\\.|[^"\\])*"|'(?:''|[^'])*')/)
    if (quoted) {
      result += token('string', quoted[0])
      index += quoted[0].length
      continue
    }

    const key = rest.match(/^[A-Za-z_][\w.-]*(?=\s*:)/)
    if (key) {
      result += token('key', key[0])
      index += key[0].length
      continue
    }

    const boolean = rest.match(/^(?:true|false|null|yes|no|on|off)\b/i)
    if (boolean) {
      result += token('boolean', boolean[0])
      index += boolean[0].length
      continue
    }

    const number = rest.match(/^[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[-+]?\d+)?\b/i)
    if (number) {
      result += token('number', number[0])
      index += number[0].length
      continue
    }

    if ('[]{}:,|-'.includes(rest[0])) {
      result += token('punctuation', rest[0])
      index += 1
      continue
    }

    result += escapeHtml(code[index])
    index += 1
  }

  return result + (comment ? token('comment', comment) : '')
}

const highlightYaml = (value: string) => value.split('\n').map(highlightYamlLine).join('\n')

const highlightedContent = computed(() => highlightYaml(props.modelValue))

const syncScroll = () => {
  if (!inputRef.value || !highlightRef.value) return
  highlightRef.value.style.transform = `translate(${-inputRef.value.scrollLeft}px, ${-inputRef.value.scrollTop}px)`
}

const handleInput = (event: Event) => {
  emit('update:modelValue', (event.target as HTMLTextAreaElement).value)
}

watch(
  () => props.modelValue,
  () => nextTick(syncScroll)
)

onMounted(syncScroll)
</script>

<style scoped>
.yaml-code-editor {
  position: relative;
  width: 100%;
  height: 100%;
  min-height: 0;
  overflow: hidden;
  border: 1px solid var(--el-border-color);
  border-radius: var(--el-border-radius-base);
  background: var(--el-fill-color-blank);
}

.yaml-highlight,
.yaml-input {
  position: absolute;
  inset: 0;
  box-sizing: border-box;
  margin: 0;
  padding: 12px;
  border: 0;
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: 13px;
  line-height: 1.55;
  tab-size: 2;
  white-space: pre;
}

.yaml-highlight {
  z-index: 0;
  width: max-content;
  min-width: 100%;
  min-height: 100%;
  overflow: visible;
  color: var(--el-text-color-primary);
  pointer-events: none;
}

.yaml-input {
  z-index: 1;
  width: 100%;
  height: 100%;
  resize: none;
  overflow: auto;
  outline: none;
  background: transparent;
  color: transparent;
  caret-color: var(--el-color-primary);
  -webkit-text-fill-color: transparent;
}

.yaml-input:focus {
  box-shadow: inset 0 0 0 1px var(--el-color-primary);
}

.yaml-input::selection {
  background: var(--el-color-primary-light-7);
  color: var(--el-text-color-primary);
  -webkit-text-fill-color: var(--el-text-color-primary);
}

.yaml-input::placeholder {
  color: var(--el-text-color-placeholder);
  -webkit-text-fill-color: var(--el-text-color-placeholder);
}

.is-readonly .yaml-input {
  cursor: default;
}

:deep(.yaml-token-key) {
  color: var(--el-color-primary);
}

:deep(.yaml-token-string) {
  color: var(--el-color-success);
}

:deep(.yaml-token-number) {
  color: var(--el-color-warning);
}

:deep(.yaml-token-boolean) {
  color: var(--el-color-danger);
}

:deep(.yaml-token-punctuation) {
  color: var(--el-text-color-secondary);
}

:deep(.yaml-token-comment) {
  color: var(--el-text-color-placeholder);
  font-style: italic;
}
</style>
