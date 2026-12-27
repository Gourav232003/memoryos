import { useQuery } from '@tanstack/react-query'
import { motion } from 'framer-motion'
import { ArrowUp, FilePlus2, FileX2, MessagesSquare, PenLine, Scale, TriangleAlert, type LucideIcon } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { ChartPanel } from '../components/charts'
import { UploadArea } from '../components/Upload'
import { Failure, Loading, Segmented } from '../components/ui'
import { api } from '../lib/api'
import { useAuth } from '../lib/auth'
import { ago, confidenceLabel, duration, number, percent, plural } from '../lib/format'
import type { DashboardData, Gaps, Memory } from '../lib/types'

const ACTIVITY: Record<string, [LucideIcon, string]> = {
  document_added: [FilePlus2, 'Added'],
  document_updated: [PenLine, 'New version of'],
  document_deleted: [FileX2, 'Deleted'],
  memory_added: [PenLine, 'Remembered'],
  contradiction_resolved: [Scale, 'Settled'],
}

const TYPE_NAMES: Record<string, [string, string]> = {
  concept: ['Concepts', 'var(--color-c1)'],
  person: ['People', 'var(--color-c2)'],
  organisation: ['Organisations', 'var(--color-c3)'],
  place: ['Places', 'var(--color-c4)'],
  event: ['Events', 'var(--color-c5)'],
  work: ['Works', 'var(--color-c6)'],
}

function AskBox() {
  const [q, setQ] = useState('')
  const navigate = useNavigate()
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        if (q.trim()) navigate(`/assistant?q=${encodeURIComponent(q.trim())}`)
      }}
      className="glass flex items-center gap-2 rounded-2xl p-2 pl-5"
    >
      <input
        aria-label="Ask your memory"
        value={q}
        onChange={(e) => setQ(e.target.value)}
        placeholder="Ask about anything you have saved"
        className="own placeholder:text-faint h-11 min-w-0 flex-1 bg-transparent outline-none"
      />
      <button type="submit" aria-label="Ask" disabled={!q.trim()} className="bg-ink text-ground grid size-10 shrink-0 place-items-center rounded-xl disabled:opacity-30">
        <ArrowUp size={18} />
      </button>
    </form>
  )
}

export default function Dashboard() {
  const { user } = useAuth()
  const [days, setDays] = useState<'7' | '30' | '90'>('30')
  const data = useQuery({
    queryKey: ['dashboard', Number(days)],
    queryFn: () => api.get<DashboardData>(`/dashboard?days=${days}`),
    placeholderData: (p) => p,
    refetchInterval: (q) => (q.state.data?.totals.processing ? 2500 : false),
  })
  const gaps = useQuery({ queryKey: ['gaps'], queryFn: () => api.get<Gaps>('/discoveries/gaps') })
  const top = useQuery({
    queryKey: ['memories', 'top'],
    queryFn: () => api.get<{ items: Memory[] }>('/memories?sort=importance&limit=3'),
  })

  if (data.isPending) return <Loading />
  if (data.isError) return <Failure error={data.error} retry={data.refetch} />
  const d = data.data
  const t = d.totals
  const first = user?.name.split(' ')[0]

  if (!t.documents && !t.memories && !t.processing) {
    return (
      <div className="mx-auto max-w-2xl pt-[6vh]">
        <h1 className="text-3xl font-semibold tracking-tight">Welcome, {first}</h1>
        <p className="text-soft mt-2 mb-8 max-w-xl text-lg">
          Add something you have read or written. It will be split into passages, its key statements remembered, and its
          concepts linked to everything you add later.
        </p>
        <UploadArea />
        <p className="text-soft mt-5">
          No file to hand?{' '}
          <Link to="/knowledge?new=note" className="text-accent hover:underline">
            Write a note
          </Link>
        </p>
      </div>
    )
  }

  const stats: [string, number, string, string][] = [
    ['Documents', t.documents, `${t.documents_this_week} this week`, '/knowledge'],
    ['Memories', t.memories, `${t.memories_this_week} this week`, '/memory'],
    ['Concepts and names', t.entities, `${plural(t.relations, 'link')}`, '/graph'],
    ['Words read', t.words, d.average_confidence === null ? '' : `Memories ${confidenceLabel(d.average_confidence).toLowerCase()} on average`, '/knowledge'],
  ]
  const biggest = Math.max(1, ...d.topics.map((x) => x.passages))
  const typeTotal = Object.values(d.entity_types).reduce((a, b) => a + b, 0)
  const r = d.retrieval

  return (
    <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="grid gap-5">
      <section className="rounded-3xl bg-linear-to-br from-[#223140] via-[#1a1f25] to-[#17181a] p-5 sm:p-8">
        <h1 className="mb-5 text-[28px] leading-tight font-semibold tracking-tight">What do you want to recall, {first}?</h1>
        <AskBox />
        <dl className="mt-7 grid grid-cols-2 gap-x-6 gap-y-5 lg:grid-cols-4">
          {stats.map(([label, value, note, to]) => (
            <Link key={label} to={to} className="group block">
              <dt className="text-soft group-hover:text-ink text-sm">{label}</dt>
              <dd className="text-3xl font-semibold tracking-tight">{number(value)}</dd>
              <dd className="text-faint text-sm">{note}</dd>
            </Link>
          ))}
        </dl>
      </section>

      {t.processing > 0 && <p role="status" className="text-soft">Reading {plural(t.processing, 'document')} now. The figures update as each one finishes.</p>}

      {t.open_contradictions > 0 && (
        <Link to="/discoveries?tab=contradictions" className="panel hover:border-line-strong flex items-center gap-3 px-5 py-4">
          <TriangleAlert size={18} className="text-warning shrink-0" />
          <span>
            Your sources disagree in {plural(t.open_contradictions, 'place')}. <span className="text-accent">Compare them</span>
          </span>
        </Link>
      )}

      <div className="flex items-center justify-between gap-4 pt-3">
        <h2 className="text-xl font-semibold">Your knowledge over time</h2>
        <Segmented
          label="Period"
          value={days}
          onChange={setDays}
          items={[{ value: '7', label: '7 days' }, { value: '30', label: '30 days' }, { value: '90', label: '90 days' }]}
        />
      </div>
      <div className="grid gap-5 lg:grid-cols-2">
        <ChartPanel
          title="Growth"
          note="Running totals"
          kind="area"
          rows={d.growth}
          series={[
            { key: 'concepts', label: 'Concepts and names', colour: '#e76624' },
            { key: 'memories', label: 'Memories', colour: '#338ced' },
            { key: 'documents', label: 'Documents', colour: '#00a888' },
          ]}
        />
        <ChartPanel
          title="Questions asked"
          note={
            r.questions
              ? `${percent(r.answered / r.questions)} answered from your sources${r.median_ms ? `, typically in ${duration(r.median_ms)}` : ''}`
              : 'Nothing asked in this period'
          }
          kind="bars"
          rows={r.daily}
          series={[
            { key: 'answered', label: 'Answered', colour: '#338ced' },
            { key: 'unanswered', label: 'Not in your sources', colour: '#e76624' },
          ]}
        />
      </div>

      <div className="grid gap-5 lg:grid-cols-[1.25fr_1fr]">
        <section className="panel p-5">
          <h2 className="mb-4 font-semibold">Most discussed topics</h2>
          {d.topics.length ? (
            <ul className="grid gap-3.5">
              {d.topics.slice(0, 7).map((x) => (
                <li key={x.id}>
                  <Link to={`/knowledge?topic=${x.id}&topicName=${encodeURIComponent(x.label)}`} className="group block" title={x.keywords.join(', ')}>
                    <div className="mb-1 flex justify-between gap-3">
                      <span className="truncate group-hover:underline">{x.label}</span>
                      <span className="text-faint shrink-0 text-sm tabular-nums">
                        {plural(x.passages, 'passage')} in {plural(x.documents, 'document')}
                      </span>
                    </div>
                    <div className="bg-line h-1.5 overflow-hidden rounded-full">
                      <div className="bg-c1 h-full rounded-full" style={{ width: percent(x.passages / biggest) }} />
                    </div>
                  </Link>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-soft">Topics appear once there are enough passages to group.</p>
          )}
          {typeTotal > 0 && (
            <div className="border-line mt-6 border-t pt-5">
              <h3 className="text-soft mb-3 text-sm">What your graph is made of</h3>
              <div className="flex h-2.5 gap-0.5 overflow-hidden rounded-full" aria-hidden>
                {Object.entries(TYPE_NAMES).map(([k, [, colour]]) =>
                  d.entity_types[k] ? <span key={k} style={{ flexGrow: d.entity_types[k], background: colour }} /> : null,
                )}
              </div>
              <ul className="text-soft mt-3 flex flex-wrap gap-x-4 gap-y-1 text-[13px]">
                {Object.entries(TYPE_NAMES).map(([k, [label, colour]]) =>
                  d.entity_types[k] ? (
                    <li key={k} className="flex items-center gap-1.5">
                      <span className="size-2 rounded-full" style={{ background: colour }} />
                      {label} <span className="text-ink tabular-nums">{d.entity_types[k]}</span>
                    </li>
                  ) : null,
                )}
              </ul>
            </div>
          )}
        </section>

        <section className="panel p-5">
          <h2 className="mb-4 font-semibold">Recent activity</h2>
          <ul className="grid gap-3">
            {d.activity.slice(0, 8).map((a) => {
              const [Icon, verb] = ACTIVITY[a.kind] ?? [MessagesSquare, '']
              const to = a.ref_id && a.kind.startsWith('document') && a.kind !== 'document_deleted' ? `/knowledge/${a.ref_id}` : null
              return (
                <li key={a.id} className="flex gap-3">
                  <Icon size={16} className="text-faint mt-1 shrink-0" />
                  <div className="min-w-0 flex-1">
                    <p className="line-clamp-2">
                      <span className="text-soft">{verb}</span>{' '}
                      {to ? <Link to={to} className="hover:underline">{a.title}</Link> : a.title}
                    </p>
                    <p className="text-faint text-[13px]">{ago(a.at)}</p>
                  </div>
                </li>
              )
            })}
          </ul>
        </section>
      </div>

      <div className="grid gap-5 lg:grid-cols-[1.25fr_1fr]">
        <section className="panel p-5">
          <div className="mb-4 flex justify-between">
            <h2 className="font-semibold">What matters most</h2>
            <Link to="/memory" className="text-accent text-sm hover:underline">All memories</Link>
          </div>
          <ul className="divide-line grid divide-y">
            {top.data?.items.map((m) => (
              <li key={m.id} className="py-3 first:pt-0 last:pb-0">
                <p className="own">{m.content}</p>
                <p className="text-faint mt-1 text-[13px]">
                  {m.evidence[0]?.document_title ?? 'From you'}, {confidenceLabel(m.confidence).toLowerCase()}
                </p>
              </li>
            ))}
          </ul>
        </section>
        <section className="panel p-5">
          <div className="mb-4 flex justify-between">
            <h2 className="font-semibold">Worth filling in</h2>
            <Link to="/discoveries?tab=gaps" className="text-accent text-sm hover:underline">All gaps</Link>
          </div>
          {gaps.data && !gaps.data.concepts.length ? (
            <p className="text-soft">Nothing stands out as thinly covered.</p>
          ) : (
            <ul className="grid gap-3">
              {gaps.data?.concepts.slice(0, 4).map((g) => (
                <li key={g.entity_id}>
                  <Link to={`/graph?focus=${g.entity_id}`} className="font-medium hover:underline">{g.name}</Link>
                  <p className="text-soft text-sm">{g.reasons[0]}</p>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
    </motion.div>
  )
}
