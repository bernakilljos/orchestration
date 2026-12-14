import { atom, read, update } from 'claude-code'
import type { Register, SessionRateLimit } from 'claude-code'

import type { CacheLife } from '../types'

// 상태줄(.claude/scripts/statusline_context.py)의 «🧠 토큰» 줄을 입력창 위 띠로 옮긴 것.
// 형식·색 임계는 그 파일과 같게 둔다: 막대 8칸(█/▒) · 50 초과 노랑 · 80 이상 빨강 · 100 이상 굵은 빨강 · 그 밖 초록.
// 색 값은 VS Code 터미널 기본 ANSI 팔레트 (상태줄이 쓰는 ANSI 36·32·33·31·90 과 같은 색).
const C = { label: '#11A8CD', green: '#0DBC79', yellow: '#E5E510', red: '#CD3131', sep: '#666666', magenta: '#BC3FBC' }

const cacheLife = atom({ plugin: 'token-band', key: 'cacheLife' } as const, null as CacheLife)
const HOUR = 3_600_000
const FIVE_MIN = 300_000
const tick = atom({ plugin: 'token-band', key: 'tick' } as const, 0)
let lastBeat = 0 // 띠 표시(band-alive-<세션>.json)를 마지막으로 쓴 시각 (ms)

const bar = (pct: number, w = 8) => {
  const p = Math.max(0, Math.min(100, pct))
  const filled = Math.round((p / 100) * w)
  return '█'.repeat(filled) + '▒'.repeat(w - filled)
}

const tone = (pct: number) => (pct >= 80 ? C.red : pct > 50 ? C.yellow : C.green)

const fmtTokens = (n: number) =>
  n >= 1_000_000 ? `${(n / 1_000_000).toFixed(1)}M` : n >= 1_000 ? `${Math.round(n / 1_000)}K` : String(n)

const two = (n: number) => String(n).padStart(2, '0')

// 상태줄이 쓰는 ANSI 색 코드 → VS Code 터미널 기본 팔레트 (같은 색으로 보이게)
const ANSI: Record<string, string> = {
  '30': '#000000', '31': '#CD3131', '32': '#0DBC79', '33': '#E5E510', '34': '#2472C8', '35': '#BC3FBC',
  '36': '#11A8CD', '37': '#E5E5E5', '90': '#666666', '91': '#F14C4C', '92': '#23D18B', '93': '#F5F543',
  '94': '#3B8EEA', '95': '#D670D6', '96': '#29B8DB', '97': '#E5E5E5',
}
type Seg = { text: string; color?: string; bold?: boolean; dim?: boolean }

// "\x1b[1;31m글자\x1b[0m" → 색·굵기 조각들 (상태줄 band-lines.json 의 원문을 그대로 그리기 위함)
const parseAnsi = (s: string): Seg[] => {
  const out: Seg[] = []
  let cur: Omit<Seg, 'text'> = {}
  const re = /\x1b\[([0-9;]*)m/g
  let last = 0
  let m: RegExpExecArray | null
  while ((m = re.exec(s)) !== null) {
    if (m.index > last) out.push({ text: s.slice(last, m.index), ...cur })
    for (const code of (m[1] || '0').split(';')) {
      if (code === '0' || code === '') cur = {}
      else if (code === '1') cur = { ...cur, bold: true }
      else if (code === '2') cur = { ...cur, dim: true }
      else if (code === '22') cur = { ...cur, bold: false, dim: false }
      else if (code === '39') cur = { ...cur, color: undefined }
      else if (ANSI[code]) cur = { ...cur, color: ANSI[code] }
    }
    last = re.lastIndex
  }
  if (last < s.length) out.push({ text: s.slice(last), ...cur })
  return out.map(x => ({ ...x, text: x.text.replace(/\x1b\[[0-9;]*[A-Za-z]/g, '') })).filter(x => x.text)
}

type BandLines = { ts: number; sid?: string; sub: string[]; fast?: string; hw?: string; llm?: string; push?: string }

// /context 항목 이름 → 한국어 (표시용 · 표에 없는 이름은 원래 이름 그대로 · 판정은 kind 로만)
const KO_CAT: Record<string, string> = {
  'Messages': '대화', 'System prompt': '시스템', 'System tools': '시스템 도구', 'MCP tools': 'MCP 도구',
  'Custom agents': '에이전트', 'Memory files': '메모리', 'Skills': '스킬', 'Tool results': '도구 결과',
}
const ctxMix: { at: number; items: string[] } = { at: 0, items: [] }

const parseBand = (text: string): BandLines | null => {
  try {
    const d = JSON.parse(text)
    return d && Array.isArray(d.sub) && typeof d.ts === 'number' ? (d as BandLines) : null
  } catch {
    return null
  }
}

// 상태줄 _fmt_reset 과 같음: 오늘이면 «2:50pm», 다른 날이면 «12/10 8:00am»
const fmtReset = (iso: string | undefined, now: Date) => {
  if (!iso) return ''
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  const hr = d.getHours() % 12 || 12
  const clock = `${hr}:${two(d.getMinutes())}${d.getHours() < 12 ? 'am' : 'pm'}`
  const sameDay = d.getFullYear() === now.getFullYear() && d.getMonth() === now.getMonth() && d.getDate() === now.getDate()
  return sameDay ? clock : `${d.getMonth() + 1}/${d.getDate()} ${clock}`
}

// 서브 등급 정본 (상태줄 statusline_context._GRADES 와 같은 표 · 모델 기준 · 모름·상속 = 상)
const _subGrade = (model?: string): '특' | '상' | '중' | '하' => {
  const m = String(model || 'inherit').toLowerCase()
  return /fable|mythos/.test(m) ? '특' : /opus|inherit/.test(m) ? '상' : /sonnet/.test(m) ? '중' : /haiku/.test(m) ? '하' : '상'
}
const _GRADE_MARK: Record<string, string> = { 특: '🔴', 상: '🟣', 중: '🔵', 하: '🟢' }

// 유휴 시간 동적 압축 (2026-12-14 사용자 «회귀 때 자동 compact» → «동적으로 · 개발할 땐 개발, 기다릴 땐 정리» · R792·R796·R799 연결)
//   판단·보존·측정 정본 = .claude/scripts/compact-policy.py (정책 sandbox-policy.json context_compaction) · 여기는 지표 수집과 공식 압축 호출만
let compactBusy = false
let lastAutoAt = 0
const ctxSamples: number[] = []          // 메인 턴 끝마다 사용률 (증가 속도)
const turnMs: number[] = []              // 메인 턴 응답 시간 (압축 전후 지연 비교)
let afterCompact: Record<string, unknown> | null = null
const COMPACT_DELAY_MS = 1500

const growthPerTurn = (xs: number[]): number | null => {
  const d: number[] = []
  for (let i = Math.max(1, xs.length - 5); i < xs.length; i++) if (xs[i] >= xs[i - 1]) d.push(xs[i] - xs[i - 1])
  return d.length ? d.reduce((x, y) => x + y, 0) / d.length : null
}

const policyRun = async ($: any, root: string, cmd: string, payload: unknown): Promise<any> => {
  const res = await $.process.run(
    ['python', '-X', 'utf8', `${root}/.claude/scripts/compact-policy.py`, cmd, '--json', JSON.stringify(payload)],
    { cwd: root, timeoutMs: 60_000 },
  )
  if (res.exitCode !== 0) return null
  try {
    return JSON.parse(String(res.stdout || '').trim() || 'null')
  } catch {
    return null
  }
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    // 시각 표시가 멈추지 않게 30초마다 다시 그림
    $.clock.every(30_000, () => update($, tick, n => n + 1))
    return next(e)
  })

  // 프롬프트 캐시 수명: 캐시를 읽거나 쓴 응답이 오면 그 시각부터 유효시간이 다시 시작된다.
  //   유효시간 = 그 응답이 1시간 캐시로 썼으면(ephemeral_1h_input_tokens > 0) 1h · 그 밖에 이미 1h 로 확인된 세션이면 1h 유지 · 아니면 5m
  on('turn.step', async function* ($, e, next) {
    const r = yield* next(e)
    const u = r.usage
    if (u && (u.cache_read_input_tokens > 0 || u.cache_creation_input_tokens > 0)) {
      const at = await $.clock.now()
      const oneHour = (u.ephemeral_1h_input_tokens ?? 0) > 0
      const fiveMin = (u.ephemeral_5m_input_tokens ?? 0) > 0
      await update($, cacheLife, prev => ({
        lastAt: at,
        ttlMs: oneHour ? HOUR : fiveMin ? FIVE_MIN : prev ? prev.ttlMs : FIVE_MIN,
      }))
      await update($, tick, n => n + 1)
    }
    return r
  })

  // 사용량이 바뀌면 다시 그림
  on('session.measure', async ($, e, next) => {
    await update($, tick, n => n + 1)
    return next(e)
  })

  // 유휴 시간 동적 압축: 메인 턴이 정상 종료(= 할 독립 작업이 없어 멈춤) · 회귀 게이트·백그라운드 에이전트 결과 대기 중일 때만
  //   compact-policy.py decide 가 사용률·대화 비중·증가 속도·캐시·예상 후속 턴·비용으로 판단 → 압축이면 보존(state/compact-handoff.json) 뒤
  //   공식 $.session.compact (/compact 와 같은 호출 · 턴 사이에서만 · 턴이 다시 시작되면 거절 = 다음 턴 끝에 재판단) → 전후 측정 기록
  on('turn.complete', async ($, e, next) => {
    const r = await next(e)
    if (e.agentId || e.reason !== 'answer') return r
    const work = (async () => {
      let mine = false
      try {
        const root = await $.session.root()
        if (afterCompact) {   // 압축 뒤 첫 턴 = 응답 지연 비교
          const prev = turnMs.length ? Math.round(turnMs.reduce((x, y) => x + y, 0) / turnMs.length) : null
          await policyRun($, root, 'record', { ...afterCompact, kind: 'after_turn', duration_ms: e.durationMs, before_avg_ms: prev })
          afterCompact = null
          turnMs.length = 0
        }
        turnMs.push(e.durationMs)
        if (turnMs.length > 10) turnMs.shift()
        if (compactBusy) return
        compactBusy = mine = true
        const u = await $.session.usage({ breakdown: 'summary' })
        const pct = u.context.percent
        if (typeof pct === 'number') {
          ctxSamples.push(pct)
          if (ctxSamples.length > 10) ctxSamples.shift()
        }
        const cats = (u.context.breakdown?.categories ?? []).filter(c => c.kind === 'used' && c.tokens > 0)
        const total = cats.reduce((x, c) => x + c.tokens, 0)
        const msg = cats.find(c => c.name === 'Messages')
        const life = read($, cacheLife)
        const now = await $.clock.now()
        const agents = (await $.agent.list())
          .filter(a => a.status === 'running' && !a.parentId && a.type !== 'main')
          .map(a => ({ id: a.id, name: a.name ?? '', type: a.type, description: String(a.description || '').slice(0, 80) }))
        const metrics = {
          sid: await $.session.id(), pct, tokens: u.context.tokens, msg_share: total > 0 && msg ? msg.tokens / total : null,
          growth_pct_per_turn: growthPerTurn(ctxSamples), cache_left_ms: life ? Math.max(0, life.lastAt + life.ttlMs - now) : 0,
          agents, last_auto_at: lastAutoAt / 1000,
        }
        const d = await policyRun($, root, 'decide', metrics)
        if (!d || !d.compact) return
        await $.clock.sleep(COMPACT_DELAY_MS)
        const t0 = await $.clock.now()
        const res: any = await $.session.compact({ instructions: d.instructions })
        const t1 = await $.clock.now()
        lastAutoAt = t1
        const after = await $.session.usage()
        const summary = (res?.messages ?? []).map((m: any) => JSON.stringify(m?.content ?? m)).join('\n')
        afterCompact = {
          kind: 'compact', sid: metrics.sid, reasons: d.reasons, skip: res?.skip ?? null,
          pct_before: pct, tokens_before: res?.tokensBefore ?? u.context.tokens, pct_after: after.context.percent,
          tokens_after: res?.tokensAfter ?? after.context.tokens, compact_usage: res?.usage ?? null, compact_ms: t1 - t0,
          keep_ids: d.keep_ids ?? [],
        }
        await policyRun($, root, 'record', { ...afterCompact, summary_text: summary })
        ctxSamples.length = 0
        $.ui.toast(`대기 중 자동 압축 — ${Math.round(Number(pct))}% → ${Math.round(Number(after.context.percent ?? 0))}%`)
      } catch {
        // 턴 진행 중 거절·조회 실패 = 다음 메인 턴 끝에 다시 판단
      } finally {
        if (mine) compactBusy = false
      }
    })()
    $.session.waitUntil(work, { label: 'auto-compact-idle' })
    return r
  })

  // 2026-12-14 사용자 «🤖️ 서브 색깔도 자주색으로 · 통일성이 없어서 헷갈려 · mods 색상은 그대로 · 맨 아래 · 멀티도»:
  //   입력창 아래 에이전트 목록(AgentRow)의 서브(local_agent)·멀티 팀원(in_process_teammate) 줄을 띠 «서브»·«멀티» 라벨과 같은 색(C.magenta)으로 ·
  //   내용은 엔진 줄과 같게 «종류(이름)  설명» · 엔진이 이미 숨긴 줄·빈 body 는 건드리지 않음 · 띠 색은 그대로
  on('ui.render', { component: 'AgentRow' }, async ($, e, next) => {
    const pr = e.props as any
    if (pr.isHidden || pr.body === '' || (pr.kind !== 'local_agent' && pr.kind !== 'in_process_teammate')) return next(e)
    const { Text } = $.ui.resolve(e)
    const head = pr.kind === 'in_process_teammate' ? (pr.name || pr.type || '') : (pr.type || pr.name || '')
    const words = pr.label || pr.description || ''
    // 12-14 사용자 «앞에 (상) 이렇게만»: 띠 서브 줄 🟣상 과 같은 등급 — 정본 statusline_context._GRADES (모델: fable·mythos 특 · opus·상속 상 · sonnet 중 · haiku 하 · 모름 = 상속 = 상)
    const grade = _subGrade(pr.model)
    return (
      // 12-14 사용자 «서브 하 3개면 아래 색깔도 녹색»: 색 = 등급 색 (띠·상태줄과 같은 체계 · 특 빨강 · 상 자주 · 중 청록 · 하 녹색)
      <Text color={({ 특: C.red, 상: C.magenta, 중: C.label, 하: C.green } as Record<string, string>)[grade]}>({grade}) {head}{words ? `  ${words}` : ''}</Text>
    )
  })

  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    if (e.props.hasSurvey) return next(e)
    await read($, tick)
    const life = await read($, cacheLife)
    const usage = await $.session.usage()
    const now = new Date(await $.clock.now())
    const { Box, Text } = $.ui.resolve(e)
    // 2026-12-04: 이 세션에서 띠 mod 가 살아 있다는 표시 — 상태줄은 이게 최근(BAND_ALIVE_SEC)에 있을 때만 토큰·서브 줄을 숨긴다
    //   (종전엔 폴더만 보고 숨겨, mod 를 아직 안 읽은 세션은 토큰이 어디에도 안 보였다). 30초에 한 번만 쓴다.
    //   칸(maxRows) 검사보다 먼저 쓴다: 상태줄이 토큰 줄까지 다 그리면 입력창 아래 칸을 다 먹어 maxRows 가 0 이 되고,
    //   그 상태에서 표시를 안 쓰면 상태줄도 안 줄어 띠가 영영 못 뜬다 (2026-12-04 실측: 낮은 VS Code 터미널 maxRows 0).
    if (now.getTime() - lastBeat >= 30_000) {
      lastBeat = now.getTime()
      try {
        const root = await $.session.root()
        await $.fs.write(`${root}/.claude/state/band-alive-${await $.session.id()}.json`, JSON.stringify({ ts: lastBeat / 1000 }))
      } catch {
        // 쓰기 실패 = 상태줄이 토큰 줄을 그대로 보여 준다 (중복일 뿐 사라지지 않음)
      }
    }

    const ctx = usage.context
    const ctxPct = ctx.percent ?? (ctx.tokens !== undefined && ctx.window > 0 ? (ctx.tokens / ctx.window) * 100 : undefined)
    const limit = (kind: string): SessionRateLimit | undefined => usage.rateLimits.find(r => r.kind === kind)
    const sep = <Text color={C.sep}> · </Text>

    const gauge = (name: string, r: SessionRateLimit | undefined) => {
      if (!r) return <Text>{name} (집계 대기)</Text>
      const reset = fmtReset(r.resetsAt, now)
      return (
        <Text>
          <Text color={tone(r.percentUsed)} bold={r.percentUsed >= 100}>
            {name} {bar(r.percentUsed)} {r.percentUsed.toFixed(0)}%
          </Text>
          {reset ? ` (reset ${reset})` : ''}
        </Text>
      )
    }

    const clock = `${two(now.getMonth() + 1)}/${two(now.getDate())} ${two(now.getHours())}:${two(now.getMinutes())}`
    // «캐시 사용 (1h 만료 11:47am)» · 지났으면 «캐시 미사용 (11:47am)» (12-11 사용자 지시 · 종전 «살아있음/만료됨») · 이번 세션 응답 전이면 «캐시 집계 전»
    const cacheEl = (() => {
      if (!life) return <Text color={C.sep}>캐시 집계 전</Text>
      const exp = new Date(life.lastAt + life.ttlMs)
      const ttl = life.ttlMs >= HOUR ? '1h' : '5m'
      const hr = exp.getHours() % 12 || 12
      const at = `${hr}:${two(exp.getMinutes())}${exp.getHours() < 12 ? 'am' : 'pm'}`
      return now.getTime() < exp.getTime()
        ? <Text><Text color={C.green}>캐시 사용</Text> ({ttl} 만료 {at})</Text>
        : <Text><Text color={C.red}>캐시 미사용</Text> ({at})</Text>
    })()

    // 서브 = 상태줄이 렌더마다 계산해 남긴 band-lines.json (계산 정본은 statusline_context.py) — 그릴 때마다 다시 읽음
    // 92차 P0 세션 격리: 이 세션 파일(band-lines-<세션>.json)을 먼저 · 없으면(옛 상태줄) 공유 파일 · 다른 세션 sid 가 적힌 값은 버림
    let band: BandLines | null = null
    {
      const st = `${await $.session.root()}/.claude/state`
      let sid = ''
      try {
        sid = await $.session.id()
      } catch {
        sid = ''   // 세션 id 를 못 받으면 공유 파일만 (종전 동작)
      }
      for (const name of [`band-lines-${sid}.json`, 'band-lines.json']) {
        try {
          const b = parseBand(await $.fs.read(`${st}/${name}`))
          if (b && (!b.sid || b.sid === sid)) {
            band = b
            break
          }
        } catch {
          // 파일 없음 = 다음 후보
        }
      }
    }
    // R430: 상태줄 자료(band-lines.json)는 상태줄이 다시 그려질 때만 갱신돼 긴 작업·대기 중엔 묵는다 → «(N분 전)» 표시가
    //   «서브가 N분 전에 끝남» 으로 읽혔다. 서브 실행 여부는 공식 API($.agent.list) 로 실시간 판정하고, 실행 중일 때만 상태줄의 자세한
    //   내용을 쓰되 60초 넘게 묵었으면 실시간 목록으로 그린다 (시각 표시 없음).
    const ageSec = band ? now.getTime() / 1000 - band.ts : Infinity
    let agents: Awaited<ReturnType<typeof $.agent.list>> = []
    try {
      agents = await $.agent.list()
    } catch {
      agents = []
    }
    const subsRun = agents.filter(a => a.kind === 'local_agent' && (a.status === 'running' || a.status === 'pending'))
    const segs = (s: string) => parseAnsi(s).map((x, i) => (
      <Text key={String(i)} color={x.color} bold={x.bold} dimColor={x.dim}>{x.text}</Text>
    ))
    const row = (icon: string, label: string, color: string, body: JSX.Element | JSX.Element[], key: string) => (
      <Text key={key} wrap="truncate-end">
        <Text color={color}>{icon} {label}</Text>
        <Text color={C.sep}>│ </Text>
        {body}
      </Text>
    )
    // 12-14 사용자 «아래랑 위 서브랑 숫자가 안 맞아»: 종전 첫 줄 = 상태줄 기록(active-agents.json) — 하위 에이전트가 띄운 에이전트가 섞이고
    //   Opus 지정 2개가 빠져 «상×1 하×2» (아래 엔진 목록은 상×2 하×1). 첫 줄을 아래 목록과 같은 정본($.agent.list · 최상위 서브만)으로 계산 ·
    //   등급 = AgentRow 와 같은 _subGrade (모델 · 지정 없음 = 엔진이 준 model) · 형식은 종전 그대로 «실행 N · 🟣상×a 🟢하×b · 최장 … · 정상|주의 10분+ · 상세 /tasks»
    const top = subsRun.filter(a => !a.parentId)
    const longest = [...top].sort((a, b) => (a.startTime || 0) - (b.startTime || 0))[0]
    const counts = (['특', '상', '중', '하'] as const)
      .map(g => [g, top.filter(a => _subGrade(a.model) === g).length] as const).filter(([, n]) => n > 0)
    const runSec = longest && longest.startTime ? Math.max(0, Math.floor((now.getTime() - longest.startTime) / 1000)) : 0
    const runTxt = runSec >= 60 ? `${Math.floor(runSec / 60)}m${String(runSec % 60).padStart(2, '0')}s` : `${runSec}s`
    const subLines: string[] = !top.length
      ? ['실행 중 없음']
      : [`실행 ${top.length} · ` + counts.map(([g, n]) => `${_GRADE_MARK[g]}${g}×${n}`).join(' ')
         + ` · 최장 ${String(longest?.description || longest?.name || longest?.type || '').replace(/^\S*[특상중하]\s/u, '').slice(0, 16)} ${runTxt}`
         + (runSec >= 600 ? ' · \x1b[33m주의 10분+\x1b[0m' : ' · \x1b[32m정상\x1b[0m') + ' · 상세 /tasks']
    // 멀티 = Agent Teams 팀원 ($.agent.list() 의 in_process_teammate) — 상태별 개수 + 이름
    let multiEl: JSX.Element
    try {
      const team = agents.filter(a => a.kind === 'in_process_teammate')
      if (!team.length) {
        multiEl = <Text color={C.sep}>실행 중 없음</Text>
      } else {
        const run = team.filter(a => a.status === 'running' || a.status === 'pending').length
        const idle = team.filter(a => a.status === 'idle' || a.status === 'waiting').length
        const done = team.length - run - idle
        const names = team.slice(0, 4).map(a => a.name || a.teammateId || a.type).join(', ')
        multiEl = (
          <Text>
            팀원 {team.length} (<Text color={run ? C.green : C.sep}>실행 {run}</Text> · 대기 {idle} · 종료 {done})
            <Text color={C.sep}> · {names}{team.length > 4 ? ` 외 ${team.length - 4}` : ''}</Text>
          </Text>
        )
      }
    } catch {
      multiEl = <Text color={C.sep}>집계 대기</Text>
    }

    const tokenRow = (
        <Text key="tok" wrap="truncate-end">
          <Text color={C.label} bold>🧠️ 토큰    </Text>
          <Text color={C.sep}>│ </Text>
          {ctxPct === undefined ? (
            <Text>{'▒'.repeat(8)} ⏳</Text>
          ) : (
            <Text color={tone(ctxPct)} bold={ctxPct >= 100}>
              {bar(ctxPct)} {ctxPct.toFixed(0)}% ({fmtTokens(ctx.tokens ?? 0)}/{fmtTokens(ctx.window)})
            </Text>
          )}
          {sep}
          {gauge('세션', limit('five_hour'))}
          {sep}
          {gauge('주간', limit('seven_day'))}
          {sep}
          <Text>{clock}</Text>
          {sep}
          {cacheEl}
          {band && band.fast ? [<Text key="fsp"> </Text>, ...segs(band.fast)] : null}
        </Text>
    )
    const subRows: JSX.Element[] = subLines.map((s, i) =>
      i === 0
        ? row('🤖️', '서브    ', C.magenta, s === '실행 중 없음' ? <Text color={C.sep}>{s}</Text> : segs(s), 'sub0')
        : <Text key={'sub' + i} wrap="truncate-end">{'           '}<Text color={C.sep}>│ </Text>{segs(s)}</Text>)
    // 2026-12-03 사용자 «↓ 4 more 가 뭐야»: 띠 칸(maxRows)보다 줄이 많으면 접혀서 토큰 줄도 안 보였다 →
    //   칸에 맞춰 토큰 → 서브 첫 줄 → 멀티 → 서브 나머지 순으로 넣고, 서브 뒷줄이 잘리면 «외 N» 을 서브 첫 줄 끝에
    // R375 76차 P1: 공식 계약 maxRows = 띠가 쓸 수 있는 전체 줄 수 (넘치면 스크롤) — 0 이면 그리지 않음(종전 Math.max(1, …) 가 1줄 강제) ·
    //   각 줄은 wrap="truncate-end" 로 1줄 고정 (긴 팀명·한글 폭 줄바꿈으로 maxRows 를 넘던 것) · 칸이 1~2 라 서브·멀티 줄이 빠지면
    //   마지막 보이는 줄 끝에 «서브 N · 멀티 M» 집계 (숨긴 정보도 확인 가능)
    const multiRow = row('👥️', '멀티    ', C.magenta, multiEl, 'multi')
    // 2026-12-04 사용자 지시: 프로젝트 줄 = 프로젝트명 + 컨텍스트 내역 — 어느 PC·프로젝트에나 있는 값만 (버전관리·스택 같은
    //   환경마다 없을 수 있는 값은 넣지 않는다). 내역 = $.session.usage({ breakdown: 'summary' }) (로컬 추정 · API 호출 X) 의
    //   차지 중(kind 'used') 항목을 큰 순서대로 비율 — 항목은 엔진이 주는 대로(고정 목록 X) · 이름만 한국어로 · 30초에 한 번 계산
    const rootName = (await $.session.root()).replace(/[\\/]+$/, '').split(/[\\/]/).pop() || ''
    if (now.getTime() - ctxMix.at >= 30_000) {
      ctxMix.at = now.getTime()
      try {
        const cats = ((await $.session.usage({ breakdown: 'summary' })).context.breakdown?.categories ?? [])
          .filter(c => c.kind === 'used' && c.tokens > 0)
        const total = cats.reduce((s, c) => s + c.tokens, 0)
        ctxMix.items = total > 0
          ? [...cats].sort((a, b) => b.tokens - a.tokens).slice(0, 4)
              .map(c => `${KO_CAT[c.name] ?? c.name} ${Math.round((c.tokens / total) * 100)}%`)
          : []
      } catch {
        ctxMix.items = []
      }
    }
    // 2026-12-04 사용자 «하드웨어 | cpu ram HDD · 작업관리자로 보기 싫다»: 값·색은 상태줄(statusline_context._band_hw)이 계산 · 여기는 그리기만
    // 2026-12-10 사용자 «하드웨어 부분은 프로젝트 아래줄로 · push 는 스킬 1% 옆에»: 하드웨어 = 프로젝트 바로 아래 자기 줄 ·
    //   줄 칸이 모자란 창(팀원 없으면 4줄 · 있으면 5줄 미만)에서만 종전처럼 프로젝트 줄 끝 (사라지지 않게)
    const cap = Math.floor(Number(e.props.maxRows))
    const teamN0 = agents.filter(a => a.kind === 'in_process_teammate').length
    const hwBody: JSX.Element[] | null = band && band.hw
      ? [...segs(band.hw), ...(ageSec > 60 ? [<Text key="hwage" color={C.sep}> · {Math.floor(ageSec / 60)}분 전 값</Text>] : [])]
      : null
    // 2026-12-11 사용자 «왜 하드웨어 줄이 안 나와»: 상태줄이 긴 프로젝트는 띠 칸이 3줄뿐이라 하드웨어가 프로젝트 줄 끝에 붙었고,
    //   그 줄이 길어 화면 폭에서 잘려 결국 안 보였다 → 서브가 없어 «실행 중 없음»뿐인 줄은 비우고 하드웨어에 자기 줄을 준다
    //   (서브가 돌고 있으면 종전처럼 프로젝트 줄 끝 · 12-10 «사라지지 않게»의 목적을 지킨다)
    const dropEmptySub = hwBody !== null && !subsRun.length && cap < (teamN0 === 0 ? 4 : 5) && cap >= (teamN0 === 0 ? 3 : 4)
    const hwOwnRow = hwBody !== null && (cap >= (teamN0 === 0 ? 4 : 5) || dropEmptySub)
    const projBody = (
      <Text>
        <Text bold>{rootName}</Text>
        <Text color={C.label}>  컨텍스트 내역 </Text>
        <Text color={C.sep}>│ </Text>
        {ctxMix.items.length ? <Text>{ctxMix.items.join(' · ')}</Text> : <Text color={C.sep}>집계 대기</Text>}
        {/* 2026-12-04 사용자 «push 했으면 push 완료 17:07 · 30분 뒤 사라지게»: 판정·시간 창은 상태줄(_band_push)이 · 여기는 그리기만 */}
        {band && band.push ? [<Text key="pushsep" color={C.sep}>  │ </Text>, <Text key="push" color={C.green}>{band.push}</Text>] : null}
        {hwBody && !hwOwnRow ? [<Text key="hwsep" color={C.sep}>  │ </Text>, <Text key="hwl" color={C.label}>하드웨어 </Text>, ...hwBody] : null}
      </Text>
    )
    const projRow = row('📁️', '프로젝트', C.label, projBody, 'proj')
    // 2026-12-08 사용자 허락 (R375 LOCAL-LLM-MODS-COMPACT) «프로젝트 바로 아래 Local LLM 한 줄» — 12-10 하드웨어가 프로젝트 아래로 내려와
    //   하드웨어 바로 아래 · 값·판정은 상태줄(statusline_context._band_llm → repair_sandbox.local_llm_status) · 여기는 그리기만 ·
    //   하드웨어가 자기 줄일 때만(칸이 모자라면 생략 — 기존 줄을 밀어내지 않음) · 값 없으면 줄 없음
    const hwRow = hwBody && hwOwnRow
      ? [row('💻️', '하드웨어', C.label, hwBody, 'hw'),
         ...(band && band.llm && cap >= (teamN0 === 0 ? 5 : 6) ? [row('🧩️', 'LocalLLM', C.label, segs(band.llm), 'llm')] : [])]
      : []
    if (!Number.isFinite(cap) || cap <= 0) return next(e)
    // 칸이 모자라고 팀원이 없으면 비어 있는 멀티 자리에 프로젝트(·하드웨어) 줄 (팀원이 있으면 멀티 먼저)
    const tail = teamN0 === 0 && cap < 4 + hwRow.length ? [projRow, ...hwRow, multiRow] : [multiRow, projRow, ...hwRow]
    const lines: JSX.Element[] = [tokenRow, ...(dropEmptySub ? [] : subRows.slice(0, 1)), ...tail, ...subRows.slice(1)].slice(0, cap)
    const cut = subRows.length - 1 - Math.max(0, cap - 2 - tail.length)
    if (cut > 0 && cap >= 3) {
      lines[1] = <Text key="sub0c" wrap="truncate-end">{subRows.slice(0, 1)}<Text color={C.sep}> 외 {cut}줄</Text></Text>
    }
    const teamN = agents.filter(a => a.kind === 'in_process_teammate').length
    const hid: string[] = []
    if (cap < 2) hid.push(`서브 ${subsRun.length}`)
    if (cap < 3) hid.push(`멀티 ${teamN}`)
    if (hid.length) {
      // R375 77차 P1: 같은 Text 끝에 붙이면 좁은 폭(bodyColumns)에서 줄 끝 생략과 함께 집계가 잘렸다 →
      //   한 줄 Box 안에서 본문은 줄어들고(flexShrink 1 · 끝 생략) 집계는 줄어들지 않게(flexShrink 0) 따로 둔다
      const last = lines.length - 1
      lines[last] = (
        <Box key="last+" flexDirection="row">
          <Box flexShrink={1}>{lines[last]}</Box>
          <Box flexShrink={0}><Text key="agg" color={C.sep}> · {hid.join(' · ')}</Text></Box>
        </Box>
      )
    }
    return <Box flexDirection="column">{lines}</Box>
  })
}
