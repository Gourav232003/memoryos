import { keepPreviousData, useQuery, useQueryClient } from '@tanstack/react-query'
import { Brain, Plus, Search, Trash2 } from 'lucide-react'
import { useDeferredValue, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { MemoryCard, MemoryEditor } from '../components/MemoryCard'
import { Button, Confirm, Empty, Failure, Loading, PageHeader, Segmented, Select, Tabs, Tag, useToast } from '../components/ui'
import { api, query } from '../lib/api'
import { plural } from '../lib/format'
import type { Memory, Period } from '../lib/types'

export default function MemoryPage() {
  const [params, setParams] = useSearchParams()
  const [adding, setAdding] = useState(false)
  const tab = params.get('tab') === 'timeline' ? 'timeline' : 'all'
  return (
    <>
      <PageHeader title="AI Memory" actions={<Button icon={Plus} tone="solid" onClick={() => setAdding(true)}>Add a memory</Button>}>
        What the system has learnt from your documents and conversations. You can correct, retire or delete any of it.
      </PageHeader>
      <Tabs label="Memory views" value={tab} onChange={(t) => setParams({ tab: t }, { replace: true })} items={[{ value: 'all', label: 'All memories' }, { value: 'timeline', label: 'Timeline' }]} />
      {tab === 'all' ? <MemoryList /> : <Timeline />}
      {adding && <MemoryEditor onClose={() => setAdding(false)} />}
    </>
  )
}

function MemoryList() {
  const [q, setQ] = useState('')
  const [kind, setKind] = useState('')
  const [status, setStatus] = useState('active')
  const [origin, setOrigin] = useState('')
  const [sort, setSort] = useState('importance')
  const [limit, setLimit] = useState(20)
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [confirm, setConfirm] = useState(false)
  const term = useDeferredValue(q)
  const client = useQueryClient()
  const toast = useToast()
  const list = useQuery({
    queryKey: ['memories', term, kind, status, origin, sort, limit],
    queryFn: () => api.get<{ items: Memory[]; total: number }>('/memories' + query({ q: term, kind, status, origin, sort, limit })),
    placeholderData: keepPreviousData,
  })
  const filtered = Boolean(term || kind || origin || status !== 'active')

  return (
    <>
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <div className="relative min-w-52 flex-1">
          <Search size={16} className="text-faint absolute top-3 left-3" />
          <input aria-label="Filter memories" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Filter" className="field pl-9!" />
        </div>
        <Select label="Kind" value={kind} onChange={setKind} options={[['', 'All kinds'], ['fact', 'Facts'], ['definition', 'Definitions'], ['event', 'Events'], ['preference', 'About you'], ['note', 'Notes']]} />
        <Select label="Origin" value={origin} onChange={setOrigin} options={[['', 'Any origin'], ['document', 'From documents'], ['conversation', 'From conversations'], ['manual', 'Written by you']]} />
        <Select label="Status" value={status} onChange={setStatus} options={[['active', 'In use'], ['outdated', 'Outdated'], ['all', 'In use and outdated']]} />
        <Select label="Sort" value={sort} onChange={setSort} options={[['importance', 'Most important'], ['newest', 'Newest'], ['confidence', 'Most certain'], ['least_confident', 'Least certain'], ['most_used', 'Most used']]} />
      </div>
      {list.isPending ? (
        <Loading />
      ) : list.isError ? (
        <Failure error={list.error} retry={list.refetch} />
      ) : list.data.total === 0 ? (
        <Empty icon={Brain} title={filtered ? 'No memories match' : 'No memories yet'}>
          {filtered ? 'Change the filters to see more.' : 'Add a document, or tell the assistant something about yourself.'}
        </Empty>
      ) : (
        <>
          <div className="text-faint mb-3 flex min-h-10 items-center justify-between text-sm">
            {selected.size ? (
              <>
                <span className="text-ink">{plural(selected.size, 'memory', 'memories')} selected</span>
                <span className="flex gap-2">
                  <Button tone="bare" onClick={() => setSelected(new Set())}>Clear selection</Button>
                  <Button tone="danger" icon={Trash2} onClick={() => setConfirm(true)}>Delete selected</Button>
                </span>
              </>
            ) : (
              plural(list.data.total, 'memory', 'memories')
            )}
          </div>
          <div className="grid gap-3">
            {list.data.items.map((m) => (
              <MemoryCard
                key={m.id}
                memory={m}
                selected={selected.has(m.id)}
                onSelect={(on) => setSelected((s) => {
                  const next = new Set(s)
                  if (on) next.add(m.id)
                  else next.delete(m.id)
                  return next
                })}
              />
            ))}
          </div>
          {list.data.items.length < list.data.total && limit < 100 && (
            <div className="mt-5 text-center"><Button onClick={() => setLimit(Math.min(100, limit + 20))}>Show more</Button></div>
          )}
        </>
      )}
      {confirm && (
        <Confirm
          title={`Delete ${plural(selected.size, 'memory', 'memories')}?`}
          body="They will no longer be used in answers. This cannot be undone."
          action="Delete"
          onClose={() => setConfirm(false)}
          onConfirm={async () => {
            await api.post('/memories/bulk-delete', { ids: [...selected] })
            setSelected(new Set())
            toast('Memories deleted')
            await client.invalidateQueries()
          }}
        />
      )}
    </>
  )
}

function periodName(iso: string, bucket: string) {
  const d = new Date(iso)
  const f = (o: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat('en-GB', { timeZone: 'UTC', ...o }).format(d)
  if (bucket === 'month') return f({ month: 'long', year: 'numeric' })
  return (bucket === 'week' ? 'Week of ' : '') + f({ day: 'numeric', month: 'long', year: 'numeric' })
}

function Timeline() {
  const [bucket, setBucket] = useState<'day' | 'week' | 'month'>('week')
  const t = useQuery({ queryKey: ['timeline', bucket], queryFn: () => api.get<Period[]>(`/memories/timeline?bucket=${bucket}`) })
  if (t.isPending) return <Loading />
  if (t.isError) return <Failure error={t.error} retry={t.refetch} />
  if (!t.data.length) return <Empty icon={Brain} title="Your timeline starts with your first document" />
  const most = Math.max(...t.data.map((p) => p.memories), 1)
  return (
    <>
      <div className="mb-6 flex"><Segmented label="Group by" value={bucket} onChange={setBucket} items={[{ value: 'day', label: 'Days' }, { value: 'week', label: 'Weeks' }, { value: 'month', label: 'Months' }]} /></div>
      <ol>
        {t.data.map((p) => (
          <li key={p.period} className="grid gap-x-8 gap-y-3 md:grid-cols-[200px_1fr]">
            <div className="md:pb-10 md:text-right">
              <h2 className="font-semibold">{periodName(p.period, bucket)}</h2>
              <p className="text-faint text-sm">{plural(p.memories, 'new memory', 'new memories')}</p>
            </div>
            <div className="border-line-strong relative border-l pb-10 pl-7">
              <span aria-hidden className="bg-accent absolute top-1 rounded-full" style={{ width: 8 + 12 * (p.memories / most), height: 8 + 12 * (p.memories / most), left: -(8 + 12 * (p.memories / most)) / 2 }} />
              {p.documents.length > 0 && (
                <p className="text-soft mb-3">
                  You added{' '}
                  {p.documents.map((d, i) => (
                    <span key={d.id}>{i > 0 && ', '}<Link to={`/knowledge/${d.id}`} className="text-ink hover:underline">{d.title}</Link>{d.version > 1 && ` (version ${d.version})`}</span>
                  ))}
                </p>
              )}
              <ul className="grid gap-2.5">{p.highlights.map((h) => <li key={h.id} className="own max-w-2xl">{h.content}</li>)}</ul>
              {p.concepts.length > 0 && (
                <div className="mt-4 flex flex-wrap items-center gap-1.5">
                  <span className="text-faint text-[13px]">First met</span>
                  {p.concepts.map((c) => <Link key={c.id} to={`/graph?focus=${c.id}`}><Tag>{c.name}</Tag></Link>)}
                </div>
              )}
            </div>
          </li>
        ))}
      </ol>
    </>
  )
}
