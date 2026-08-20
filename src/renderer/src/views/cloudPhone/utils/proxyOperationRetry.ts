const wait = (milliseconds: number, signal?: AbortSignal) =>
  new Promise<void>((resolve, reject) => {
    function handleAbort() {
      clearTimeout(timer)
      signal?.removeEventListener('abort', handleAbort)
      reject(signal?.reason || new Error('Request aborted'))
    }

    const timer = setTimeout(() => {
      signal?.removeEventListener('abort', handleAbort)
      resolve()
    }, milliseconds)
    if (!signal) return
    if (signal.aborted) {
      handleAbort()
      return
    }
    signal.addEventListener('abort', handleAbort, { once: true })
  })

export const isProxyContainerNotReadyError = (error: unknown) => {
  const candidate = error as {
    msg?: unknown
    message?: unknown
    response?: { data?: { msg?: unknown; message?: unknown } }
  }
  const messages = [
    candidate?.msg,
    candidate?.message,
    candidate?.response?.data?.msg,
    candidate?.response?.data?.message
  ]
  return messages.some(
    (message) =>
      typeof message === 'string' &&
      (/container not ready:\s*no ipv4 found for container/i.test(message) ||
        /18183\/api\/(?:get|set)Proxy[\s\S]*connection refused/i.test(message) ||
        /instance (?:is )?(?:not running|rebooting|starting)/i.test(message) ||
        /实例未运行[，,\s]*当前状态[:：]\s*(?:rebooting|starting)/i.test(message))
  )
}

export const isRequestTimeoutError = (error: unknown) => {
  const candidate = error as { code?: unknown; message?: unknown }
  return (
    candidate?.code === 'ECONNABORTED' ||
    (typeof candidate?.message === 'string' && /timeout of \d+ms exceeded/i.test(candidate.message))
  )
}

export const retryProxyDeviceOperation = async <T>(
  operation: () => Promise<T>,
  signal?: AbortSignal,
  options: { timeoutMs?: number; intervalMs?: number; retryOnTimeout?: boolean } = {}
): Promise<T> => {
  const timeoutMs = options.timeoutMs ?? 120 * 1000
  const intervalMs = options.intervalMs ?? 1500
  const deadline = Date.now() + timeoutMs
  let lastError: unknown

  while (Date.now() <= deadline) {
    try {
      return await operation()
    } catch (error) {
      if (
        !isProxyContainerNotReadyError(error) &&
        !(options.retryOnTimeout && isRequestTimeoutError(error))
      ) {
        throw error
      }
      lastError = error
    }

    const remaining = deadline - Date.now()
    if (remaining <= 0) break
    await wait(Math.min(intervalMs, remaining), signal)
  }

  throw lastError || new Error('Device service did not become ready')
}
