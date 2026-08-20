declare module 'js-yaml' {
  export function load(content: string): unknown

  const yaml: {
    load: typeof load
  }

  export default yaml
}
