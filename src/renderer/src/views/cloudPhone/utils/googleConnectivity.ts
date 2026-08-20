import type { Device } from '@shared/ipc/data.types'
import { getErrorMessage } from '@shared/api'
import { postDeviceModuleJson } from '@renderer/utils/deviceApi'

const GOOGLE_CONNECTIVITY_COMMAND = `
if command -v curl >/dev/null 2>&1; then
  curl -L --fail --silent --show-error --max-time 10 -o /dev/null https://www.google.com/generate_204
elif command -v wget >/dev/null 2>&1; then
  wget -q -T 10 -O /dev/null https://www.google.com/generate_204
else
  ping -c 1 -W 5 www.google.com >/dev/null 2>&1
fi
`

interface ShellResult {
  exit_code?: number
  output?: string
  error?: string
}

export interface GoogleConnectivityResult {
  connected: boolean
  error?: string
}

const executeShell = (device: Device, command: string, signal?: AbortSignal) =>
  postDeviceModuleJson<ShellResult>(
    device,
    'system',
    'shell',
    { command, is_root: false },
    { signal }
  )

export const checkGoogleConnectivity = async (
  device: Device,
  signal?: AbortSignal
): Promise<GoogleConnectivityResult> => {
  try {
    const result = await executeShell(device, GOOGLE_CONNECTIVITY_COMMAND, signal)

    const exitCode = Number(result?.exit_code)
    if (exitCode === 0) return { connected: true }

    return {
      connected: false,
      error: result?.error || result?.output || `exit code: ${exitCode}`
    }
  } catch (error) {
    return {
      connected: false,
      error: getErrorMessage(error, 'Google connectivity check unavailable')
    }
  }
}
