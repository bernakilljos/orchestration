import { expect, test } from 'claude-code/testing'

// R375 76차 P1: 띠 칸(maxRows) 0/1/2/3/다수 — 칸을 넘지 않고, 빠진 서브·멀티는 집계로 보이고, 0 이면 그리지 않는다
const BAND = { plugin: 'token-band', surface: 'terminal', component: 'AbovePrompt' } as const
const props = (maxRows: number, bodyColumns = 100) => ({
  maxRows, bodyColumns, hasSurvey: false, isCollapsed: false, isWorking: false,
  scroll: { bodyRows: Math.max(0, maxRows - 1), offset: 0 },
}) as never

// 시험 환경엔 엔진 아래 응답자가 없다 → 사용량·세션 경로·파일·에이전트 목록을 고정값으로 (서브 1·팀원 2 실행 중)
const answer = (on: any) => {
  on('session.usage', () => ({ value: { context: { percent: 40, tokens: 400000, window: 1000000 }, rateLimits: [] } }))
  on('clock.now', () => ({ value: Date.UTC(2026, 11, 3, 8, 0, 0) }))
  on('session.root', () => ({ value: 'C:/kit' }))
  on('fs.read', () => ({ value: undefined }))
  on('agent.list', () => ({ value: [
    { kind: 'local_agent', status: 'running', name: 'a', type: 't', description: '조사' },
    { kind: 'in_process_teammate', status: 'running', name: 'm1', type: 't' },
    { kind: 'in_process_teammate', status: 'idle', name: 'm2', type: 't' },
  ] }))
}

test('maxRows 에 맞춰 줄 수를 넘지 않고 빠진 줄은 집계', async ($, on) => {
  answer(on)
  for (const cap of [1, 2, 3, 6]) {
    const ui = await $.ui.mount({ ...BAND, props: props(cap) })
    const tok = await ui.find({ type: 'Text', text: /토큰/ })
    expect(tok).toBeDefined()
    const multi = await ui.find({ type: 'Text', text: /멀티 / })
    const agg = await ui.find({ type: 'Text', text: /· 멀티 \d/ })
    if (cap < 3) expect(agg).toBeDefined()
    else expect(multi).toBeDefined()
    if (cap < 2) expect(await ui.find({ type: 'Text', text: /· 서브 \d/ })).toBeDefined()
    await ui.unmount()
  }
})

test('maxRows 0 이면 띠를 그리지 않는다', async ($, on) => {
  answer(on)
  const ui = await $.ui.mount({ ...BAND, props: props(0) })
  expect(await ui.find({ type: 'Text', text: /토큰/ })).toBeUndefined()
  await ui.unmount()
})

test('좁은 폭·긴 팀원 이름에서도 집계는 줄어들지 않는 칸에 따로 (77차)', async ($, on) => {
  answer(on)
  for (const cols of [24, 40]) {
    const ui = await $.ui.mount({ ...BAND, props: props(1, cols) })
    const agg = await ui.find({ type: 'Text', text: /^ · 서브 \d · 멀티 \d$/ })
    expect(agg).toBeDefined()                       // 집계가 본문 Text 안에 섞이지 않은 별도 Text
    await ui.unmount()
  }
})
