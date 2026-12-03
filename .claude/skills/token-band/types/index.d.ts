// 프롬프트 캐시 수명: 마지막 응답 시각(ms) + 그 응답 기준 캐시 유효시간(ms) · 응답 전 = null
export type CacheLife = { lastAt: number; ttlMs: number } | null

declare module 'claude-code' {
  interface PluginState {
    'token-band': { cacheLife: CacheLife; tick: number }
  }
}
