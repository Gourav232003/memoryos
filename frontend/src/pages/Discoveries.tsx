import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Check, CircleDashed, CircleDot, Compass, RefreshCw, Scale } from 'lucide-react'
import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { Button, Confidence, Empty, Failure, Loading, PageHeader, Segmented, Select, Tabs, Tag, useToast } from '../components/ui'
import { api, query } from '../lib/api'
import { ago, date, percent, plural } from '../lib/format'
import type { Connection, Contradiction, Gaps, Memory, PathStep, Recommendation, Topic } from '../lib/types'

type Tab = 'connections' | 'contradictions' | 'gaps' | 'topics' | 'path'

export default function Discoveries() {
  const [params, setParams] = useSearchParams()
  const [busy, setBusy] = useState(false)
  const client = useQueryClient()
  const toast = useToast()
  const tab = (params.get('tab') ?? 'connections') as Tab
  const open = useQuery({ queryKey: ['contradictions', 'open'], queryFn: () => api.get<Contradiction[]>('/discoveries/contradictions?status=open') })
  return (
    <>
      <PageHeader
        title="Discoveries"
        actions={
          <Button icon={RefreshCw} busy={busy} onClick={async () => {
            setBusy(true)
            try {
              await api.post('/discoveries/refresh')
              toast('Looking again. New findings appear here as they are made.')
              await new Promise((done) => setTimeout(done, 4000))
              await client.invalidateQueries()
            } catch (e) {
              toast((e as Error).message, 'error')
            }
            setBusy(false)
          }}>Look again</Button>
        }
      >
        Patterns found across everything you have saved: links you may have missed, sources that disagree, and what is still thin.
      </PageHeader>
      <Tabs<Tab>
        label="Discoveries"
        value={tab}
        onChange={(t) => setParams({ tab: t }, { replace: true })}
        items={[
          { value: 'connections', label: 'Connections' },
          { value: 'contradictions', label: 'Contradiction radar', count: open.data?.length },
          { value: 'gaps', label: 'Knowledge gaps' },
          { value: 'topics', label: 'Recurring topics' },
          { value: 'path', label: 'Learning path' },
        ]}
      />
      {tab === 'connections' && <Connections />}
      {tab === 'contradictions' && <Contradictions />}
      {tab === 'gaps' && <GapsView />}
      {tab === 'topics' && <Topics />}
      {tab === 'path' && <LearningPath target={params.get('target') ?? ''} onTarget={(t) => setParams({ tab: 'path', target: t }, { replace: true })} />}
    </>
  )
}

const Quiet = ({ title, children }: { title: string; children: string }) => <Empty icon={Compass} title={title}>{children}</Empty>

function Connections() {
  const [sort, setSort] = useState<'surprising' | 'strongest'>('surprising')
  const q = useQuery({ queryKey: ['connections', sort], queryFn: () => api.get<Connection[]>(`/discoveries/connections?sort=${sort}`) })
  if (q.isPending) return <Loading />
  if (q.isError) return <Failure error={q.error} retry={q.refetch} />
  if (!q.data.length) return <Quiet title="No connections yet">They appear when two documents cover related ground. Add a few more.</Quiet>
  return (
    <>
      <div className="mb-5 flex"><Segmented label="Order" value={sort} onChange={setSort} items={[{ value: 'surprising', label: 'Least expected' }, { value: 'strongest', label: 'Strongest' }]} /></div>
      <ul className="grid gap-4">
        {q.data.map((c) => (
          <li key={c.id} className="panel p-5">
            <div className="grid gap-5 md:grid-cols-2 md:gap-8">
              {[c.a, c.b].map((side) => (
                <div key={side.id} className="min-w-0">
                  <Link to={`/knowledge/${side.id}`} className="font-semibold hover:underline">{side.title}</Link>
                  <p className="own text-soft mt-1.5 line-clamp-5">{side.excerpt}</p>
                </div>
              ))}
            </div>
            <div className="border-line mt-4 flex flex-wrap items-center gap-1.5 border-t pt-3.5">
              <span className="text-faint mr-1 text-[13px]">{percent(c.similarity)} similar in meaning{c.shared.length ? ', both mention' : ''}</span>
              {c.shared.slice(0, 6).map((s) => <Tag key={s}>{s}</Tag>)}
              <Link to={`/assistant?q=${encodeURIComponent(`How does ${c.a.title} relate to ${c.b.title}?`)}`} className="text-accent ml-auto text-sm hover:underline">Ask how they relate</Link>
            </div>
          </li>
        ))}
      </ul>
    </>
  )
}

const RESOLUTION: Record<string, string> = { keep_a: 'Kept the first', keep_b: 'Kept the second', keep_both: 'Kept both', dismiss: 'Dismissed' }

function Side({ m }: { m: Memory }) {
  const e = m.evidence[0]
  return (
    <div className="flex min-w-0 flex-col">
      <p className="own flex-1 text-[1.25em]!">{m.content}</p>
      <div className="text-faint mt-3 grid gap-1.5 text-sm">
        <span>
          {e?.document_id ? <Link to={`/knowledge/${e.document_id}${e.chunk_id ? `?passage=${e.chunk_id}` : ''}`} className="text-accent hover:underline">{e.document_title}</Link> : 'You said this'}, {date(m.created_at)}
        </span>
        <Confidence value={m.confidence} />
      </div>
    </div>
  )
}

function Contradictions() {
  const [status, setStatus] = useState<'open' | 'resolved' | 'dismissed'>('open')
  const [busy, setBusy] = useState('')
  const client = useQueryClient()
  const toast = useToast()
  const q = useQuery({ queryKey: ['contradictions', status], queryFn: () => api.get<Contradiction[]>(`/discoveries/contradictions?status=${status}`) })
  const resolve = async (id: string, action: string, done: string) => {
    setBusy(id)
    try {
      await api.post(`/discoveries/contradictions/${id}/resolve`, { action })
      toast(done)
      await client.invalidateQueries()
    } catch (e) {
      toast((e as Error).message, 'error')
    }
    setBusy('')
  }
  return (
    <>
      <div className="mb-5 flex"><Segmented label="Status" value={status} onChange={setStatus} items={[{ value: 'open', label: 'To settle' }, { value: 'resolved', label: 'Settled' }, { value: 'dismissed', label: 'Dismissed' }]} /></div>
      {q.isPending ? <Loading /> : q.isError ? <Failure error={q.error} retry={q.refetch} /> : !q.data.length ? (
        <Empty icon={Scale} title={status === 'open' ? 'Your sources agree' : 'Nothing here'}>{status === 'open' ? 'When two statements cannot both be true, they are set side by side here.' : undefined}</Empty>
      ) : (
        <ul className="grid gap-4">
          {q.data.map((c) => (
            <li key={c.id} className="panel p-5 sm:p-6">
              <div className="divide-line grid gap-6 max-md:divide-y md:grid-cols-2 md:gap-0 md:divide-x">
                <div className="max-md:pb-6 md:pr-8"><Side m={c.memory_a} /></div>
                <div className="md:pl-8"><Side m={c.memory_b} /></div>
              </div>
              <p className="text-soft mt-5">{c.explanation}</p>
              {status === 'open' ? (
                <div className="mt-4 flex flex-wrap gap-2">
                  <Button disabled={busy === c.id} onClick={() => resolve(c.id, 'keep_a', 'Kept the first. The other is marked outdated.')}>Keep the first</Button>
                  <Button disabled={busy === c.id} onClick={() => resolve(c.id, 'keep_b', 'Kept the second. The other is marked outdated.')}>Keep the second</Button>
                  <Button disabled={busy === c.id} onClick={() => resolve(c.id, 'keep_both', 'Kept both')}>Both can be true</Button>
                  <Button tone="bare" disabled={busy === c.id} onClick={() => resolve(c.id, 'dismiss', 'Dismissed')}>Not a contradiction</Button>
                </div>
              ) : (
                <p className="text-faint mt-3 text-sm">{RESOLUTION[c.resolution ?? ''] ?? c.resolution}</p>
              )}
            </li>
          ))}
        </ul>
      )}
    </>
  )
}

function GapsView() {
  const q = useQuery({ queryKey: ['gaps'], queryFn: () => api.get<Gaps>('/discoveries/gaps') })
  if (q.isPending) return <Loading />
  if (q.isError) return <Failure error={q.error} retry={q.refetch} />
  const { concepts, questions } = q.data
  if (!concepts.length && !questions.length) return <Quiet title="No gaps stand out">Gaps are concepts you keep meeting but have little written about, and questions your sources could not answer.</Quiet>
  return (
    <div className="grid items-start gap-8 lg:grid-cols-[1.4fr_1fr]">
      <section>
        <h2 className="mb-4 text-lg font-semibold">Mentioned, but thinly covered</h2>
        <ul className="panel divide-line divide-y">
          {concepts.map((g) => (
            <li key={g.entity_id} className="flex items-start justify-between gap-4 px-5 py-4">
              <div>
                <Link to={`/graph?focus=${g.entity_id}`} className="font-semibold hover:underline">{g.name}</Link>
                <p className="text-soft">{g.reasons.join('. ')}</p>
              </div>
              <Link to={`/discoveries?tab=path&target=${g.entity_id}`} className="text-accent shrink-0 text-sm hover:underline">Plan it</Link>
            </li>
          ))}
        </ul>
      </section>
      <section>
        <h2 className="mb-4 text-lg font-semibold">Asked, but not answered</h2>
        {questions.length ? (
          <ul className="grid gap-4">
            {questions.map((x) => (
              <li key={x.question} className="border-line border-t pt-3"><p className="own">{x.question}</p><p className="text-faint text-sm">{x.times > 1 ? `Asked ${x.times} times, last ` : 'Asked '}{ago(x.last_asked)}</p></li>
            ))}
          </ul>
        ) : <p className="text-soft">Every question so far had an answer in your sources.</p>}
      </section>
    </div>
  )
}

function Topics() {
  const q = useQuery({ queryKey: ['topics'], queryFn: () => api.get<Topic[]>('/discoveries/topics') })
  if (q.isPending) return <Loading />
  if (q.isError) return <Failure error={q.error} retry={q.refetch} />
  if (!q.data.length) return <Quiet title="No topics yet">Passages are grouped into topics once there are enough of them.</Quiet>
  return (
    <ul className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
      {q.data.map((t) => (
        <li key={t.id} className="panel hover:border-line-strong relative flex flex-col p-5">
          <Link to={`/knowledge?topic=${t.id}&topicName=${encodeURIComponent(t.label)}`} className="text-lg leading-snug font-semibold after:absolute after:inset-0">{t.label}</Link>
          <p className="text-soft mt-2 flex-1">{t.keywords.slice(0, 6).join(', ')}</p>
          <p className="text-faint mt-4 text-sm">{plural(t.passages, 'passage')} in {plural(t.documents, 'document')}</p>
        </li>
      ))}
    </ul>
  )
}

const STATUS = {
  known: { icon: Check, text: 'You have this covered', style: 'text-accent' },
  partial: { icon: CircleDot, text: 'Partly covered', style: 'text-warning' },
  new: { icon: CircleDashed, text: 'New to you', style: 'text-faint' },
}
const ROLE = { before: 'Comes first', target: 'Your goal', after: 'Then explore' }

function LearningPath({ target, onTarget }: { target: string; onTarget: (id: string) => void }) {
  const recs = useQuery({ queryKey: ['recommendations'], queryFn: () => api.get<Recommendation[]>('/discoveries/recommendations') })
  const aim = target || recs.data?.[0]?.entity_id
  const path = useQuery({ queryKey: ['path', aim], enabled: Boolean(aim), queryFn: () => api.get<PathStep[]>('/discoveries/learning-path' + query({ target: aim })) })
  if (recs.isPending || (aim && path.isPending)) return <Loading />
  if (path.isError) return <Failure error={path.error} retry={path.refetch} />
  if (!path.data?.length) return <Quiet title="No path to suggest yet">A path is built from the concepts in your documents and how they depend on each other.</Quiet>
  const goal = path.data.find((s) => s.role === 'target')
  const options = (recs.data ?? []).map((r): [string, string] => [r.entity_id, r.name])
  if (goal && !options.some(([id]) => id === goal.entity_id)) options.unshift([goal.entity_id, goal.name])
  return (
    <div className="grid items-start gap-8 lg:grid-cols-[1.4fr_1fr]">
      <section>
        <div className="mb-6 flex flex-wrap items-center gap-3">
          <h2 className="text-lg font-semibold">A path to</h2>
          <Select label="Goal" value={goal?.entity_id ?? ''} onChange={onTarget} options={options} />
        </div>
        <ol>
          {path.data.map((s, i) => {
            const { icon: Icon, text, style } = STATUS[s.status]
            return (
              <li key={s.entity_id} className="grid grid-cols-[28px_1fr] gap-4">
                <div className="grid grid-rows-[28px_1fr] justify-items-center">
                  <span className="bg-raised grid size-7 place-items-center rounded-full"><Icon size={15} className={style} /></span>
                  {i < path.data.length - 1 && <span className="bg-line-strong w-px" />}
                </div>
                <div className="pb-7">
                  <Link to={`/graph?focus=${s.entity_id}`} className={s.role === 'target' ? 'text-xl font-semibold hover:underline' : 'font-semibold hover:underline'}>{s.name}</Link>
                  <p className="text-faint text-sm">{ROLE[s.role]}. {text}</p>
                  {s.documents.length > 0 && <p className="text-soft mt-1">Read {s.documents.slice(0, 2).map((d, j) => <span key={d.id}>{j > 0 && ' and '}<Link to={`/knowledge/${d.id}`} className="text-accent hover:underline">{d.title}</Link></span>)}</p>}
                </div>
              </li>
            )
          })}
        </ol>
      </section>
      <section>
        <h2 className="mb-1 text-lg font-semibold">Suggested for you</h2>
        <p className="text-soft mb-4">Based on what you read, ask about and have yet to cover.</p>
        <ul className="panel divide-line divide-y">
          {recs.data?.map((r) => (
            <li key={r.entity_id} className="px-5 py-3.5">
              <button type="button" onClick={() => onTarget(r.entity_id)} className="font-semibold hover:underline">{r.name}</button>
              {r.related_to.length > 0 && <p className="text-soft text-sm">Close to {r.related_to.slice(0, 3).join(', ')}</p>}
            </li>
          ))}
        </ul>
      </section>
    </div>
  )
}
