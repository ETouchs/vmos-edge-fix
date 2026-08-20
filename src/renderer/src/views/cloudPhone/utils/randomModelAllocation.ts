export const buildShuffledCycle = <T>(
  items: readonly T[],
  count: number,
  random: () => number = Math.random
): T[] => {
  if (items.length === 0 || count <= 0) return []

  const shuffled = [...items]

  for (let index = shuffled.length - 1; index > 0; index -= 1) {
    const randomIndex = Math.floor(random() * (index + 1))
    const current = shuffled[index]
    shuffled[index] = shuffled[randomIndex]
    shuffled[randomIndex] = current
  }

  return Array.from({ length: count }, (_, index) => shuffled[index % shuffled.length])
}

export const addIpv4Offset = (address: string, offset: number): string => {
  const octets = address.split('.').map(Number)
  const isValidAddress =
    octets.length === 4 &&
    octets.every((octet) => Number.isInteger(octet) && octet >= 0 && octet <= 255)

  if (!isValidAddress || !Number.isInteger(offset) || offset < 0) {
    throw new Error(`Invalid IPv4 address or offset: ${address}, ${offset}`)
  }

  const value = ((octets[0] * 256 + octets[1]) * 256 + octets[2]) * 256 + octets[3] + offset

  if (value > 0xffffffff) {
    throw new Error(`IPv4 address overflow: ${address} + ${offset}`)
  }

  return [
    Math.floor(value / 0x1000000),
    Math.floor(value / 0x10000) % 0x100,
    Math.floor(value / 0x100) % 0x100,
    value % 0x100
  ].join('.')
}
