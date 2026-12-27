import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { FileSpreadsheet, FileText, Library, Loader2, NotebookPen, Plus, Search, TriangleAlert, X } from 'lucide-react'
import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { NoteModal, UploadModal } from '../components/Upload'
import { Button, Empty, Failure, IconButton, Loading, PageHeader, Segmented, Select, Tag } from '../components/ui'
import { api, query } from '../lib/api'
import { ago, bytes, date, duration, number, percent, plural } from '../lib/format'
import type { Doc, Hit, SearchResult } from '../lib/types'

const PAGE = 24

export default function Knowledge() {
  const [params, setParams] = useSearchParams()
  const [dialog, setDialog] = useState<'upload' | 'note' | null>(params.get('new') === 'note' ? 'note' : null)
  const search = params.get('search') ?? ''
  const topic = params.get('topic')
  const set = (change: Record<string, string | null>) =>
    setParams(
      (p) => {
        for (const [k, v] of Object.entries(change)) {
          if (v) p.set(k, v)
          else p.delete(k)
        }
        return p
      },
      { replace: true },
    )
  const [text, setText] = useState(search)
  const [seen, setSeen] = useState(search)
  if (seen !== search) {
    setSeen(search)
    setText(search)
  }

  return (
    <>
      <PageHeader
        title="My Knowledge"
        actions={
          <>
            <Button icon={NotebookPen} onClick={() => setDialog('note')}>Write a note</Button>
            <Button icon={Plus} tone="solid" onClick={() => setDialog('upload')}>Add documents</Button>
          </>
        }
      >
        Search by meaning, not only by words. Try “machine learning concepts I studied last week”.
      </PageHeader>
      <form
        role="search"
        className="relative mb-6"
        onSubmit={(e) => {
          e.preventDefault()
          set({ search: text.trim() || null })
        }}
      >
        <Search size={18} className="text-faint absolute top-3.5 left-4" />
        <input
          aria-label="Search your knowledge"
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="Search everything you have saved"
          className="field h-12! rounded-xl! pr-12 pl-11! text-base"
        />
        {(text || topic) && (
          <IconButton
            icon={X}
            label="Clear search"
            className="absolute top-1.5 right-1.5"
            onClick={() => {
              setText('')
              set({ search: null, topic: null, topicName: null })
            }}
          />
        )}
      </form>
      {search || topic ? (
        <Results
          key={`${search}|${topic}`}
          search={search || params.get('topicName') || ''}
          topic={topic}
          topicName={params.get('topicName')}
          clearTopic={() => set({ topic: null, topicName: null })}
        />
      ) : (
        <Documents onAdd={() => setDialog('upload')} />
      )}
      {dialog === 'upload' && <UploadModal onClose={() => setDialog(null)} />}
      {dialog === 'note' && (
        <NoteModal
          onClose={() => {
            setDialog(null)
            set({ new: null })
          }}
        />
      )}
    </>
  )
}

function Documents({ onAdd }: { onAdd: () => void }) {
  const [type, setType] = useState('')
  const [tag, setTag] = useState('')
  const [sort, setSort] = useState('newest')
  const [limit, setLimit] = useState(PAGE)
  const docs = useQuery({
    queryKey: ['documents', type, tag, sort, limit],
    queryFn: () =>
      api.get<{ items: Doc[]; total: number; tags: string[] }>('/documents' + query({ file_type: type, tag, sort, limit })),
    placeholderData: keepPreviousData,
    refetchInterval: (q) =>
      q.state.data?.items.some((d) => d.status === 'queued' || d.status === 'processing') ? 1500 : false,
  })
  if (docs.isPending) return <Loading />
  if (docs.isError) return <Failure error={docs.error} retry={docs.refetch} />
  const { items, total, tags } = docs.data
  if (!total && !type && !tag) {
    return (
      <Empty icon={Library} title="Nothing saved yet" action={<Button tone="solid" icon={Plus} onClick={onAdd}>Add documents</Button>}>
        Add PDFs, Word files, notes or spreadsheets. You can search and question them as soon as they have been read.
      </Empty>
    )
  }
  return (
    <>
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <Select label="File type" value={type} onChange={setType} options={[['', 'All types'], ['pdf', 'PDF'], ['docx', 'Word'], ['md', 'Markdown and notes'], ['txt', 'Text'], ['csv', 'CSV']]} />
        {tags.length > 0 && <Select label="Tag" value={tag} onChange={setTag} options={[['', 'All tags'], ...tags.map((t): [string, string] => [t, t])]} />}
        <Select label="Sort" value={sort} onChange={setSort} options={[['newest', 'Newest first'], ['oldest', 'Oldest first'], ['title', 'Title'], ['size', 'Largest']]} />
        <span className="text-faint ml-auto text-sm">{plural(total, 'document')}</span>
      </div>
      {items.length ? (
        <ul className="panel divide-line divide-y overflow-hidden">
          {items.map((d) => <DocRow key={d.id} doc={d} onTag={setTag} />)}
        </ul>
      ) : (
        <Empty icon={Search} title="No documents match these filters" />
      )}
      {items.length < total && (
        <div className="mt-5 text-center">
          <Button onClick={() => setLimit(Math.min(200, limit + PAGE))}>Show more</Button>
        </div>
      )}
    </>
  )
}

function DocRow({ doc: d, onTag }: { doc: Doc; onTag: (t: string) => void }) {
  const Icon = d.file_type === 'csv' ? FileSpreadsheet : FileText
  const working = d.status === 'queued' || d.status === 'processing'
  return (
    <li className="hover:bg-raised/40 flex gap-4 px-5 py-4 transition-colors">
      <Icon size={19} strokeWidth={1.5} className="text-faint mt-0.5 shrink-0" />
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-baseline gap-x-3">
          <Link to={`/knowledge/${d.id}`} className="min-w-0 truncate font-semibold hover:underline">{d.title}</Link>
          {d.version > 1 && <span className="text-faint text-sm">Version {d.version}</span>}
        </div>
        {working ? (
          <p role="status" className="text-soft mt-0.5 flex items-center gap-2"><Loader2 size={14} className="animate-spin" /> Reading and connecting it</p>
        ) : d.status === 'failed' ? (
          <p className="mt-0.5 flex items-center gap-2"><TriangleAlert size={14} className="text-critical-ink shrink-0" /> {d.error ?? 'This document could not be read'}</p>
        ) : (
          d.summary && <p className="text-soft mt-0.5 line-clamp-2">{d.summary}</p>
        )}
        <div className="text-faint mt-2 flex flex-wrap items-center gap-x-3 gap-y-1.5 text-[13px]">
          <span>{d.file_type.toUpperCase()}, {bytes(d.size_bytes)}</span>
          {d.word_count > 0 && <span>{number(d.word_count)} words</span>}
          <span title={date(d.created_at)}>{ago(d.created_at)}</span>
          {d.tags.map((t) => <Tag key={t} onClick={() => onTag(t)}>{t}</Tag>)}
        </div>
      </div>
    </li>
  )
}

function Results({ search, topic, topicName, clearTopic }: { search: string; topic: string | null; topicName: string | null; clearTopic: () => void }) {
  const [mode, setMode] = useState<'hybrid' | 'vector' | 'keyword'>('hybrid')
  const [k, setK] = useState(10)
  const results = useQuery({
    queryKey: ['search', search, mode, topic, k],
    enabled: Boolean(search),
    queryFn: () => api.post<SearchResult>('/search', { query: search, mode, k, topic_id: topic }),
    placeholderData: keepPreviousData,
  })
  const r = results.data
  return (
    <>
      <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
        <Segmented
          label="Search method"
          value={mode}
          onChange={setMode}
          items={[{ value: 'hybrid', label: 'Best match' }, { value: 'vector', label: 'Meaning' }, { value: 'keyword', label: 'Exact words' }]}
        />
        {r && (
          <p className="text-faint text-sm" role="status">
            {plural(r.hits.length, 'passage')} in {duration(Object.values(r.timings).reduce((a, b) => a + b, 0))}
          </p>
        )}
      </div>
      {topic && (
        <p className="mb-4 flex items-center gap-2">
          Within the topic <strong>{topicName}</strong>
          <button type="button" onClick={clearTopic} className="text-accent hover:underline">Search everywhere</button>
        </p>
      )}
      {r?.since && (
        <p className="text-soft mb-4">
          Showing what you added from {date(r.since)}{r.until && ` to ${date(r.until)}`}
          {r.interpreted_as && <>, about “{r.interpreted_as}”</>}
        </p>
      )}
      {results.isPending ? (
        <Loading />
      ) : results.isError ? (
        <Failure error={results.error} retry={results.refetch} />
      ) : r!.hits.length === 0 && r!.memories.length === 0 ? (
        <Empty icon={Search} title="Nothing matches">Try other words, or choose Meaning to look past exact wording.</Empty>
      ) : (
        <div className="grid items-start gap-6 lg:grid-cols-[1fr_300px]">
          <ol className="grid gap-3">
            {r!.hits.map((h) => <HitCard key={h.id} hit={h} />)}
            {r!.hits.length === k && k < 50 && (
              <li className="text-center"><Button onClick={() => setK(Math.min(50, k + 15))}>Show more</Button></li>
            )}
          </ol>
          {r!.memories.length > 0 && (
            <aside className="lg:sticky lg:top-6">
              <h2 className="mb-3 font-semibold">Related memories</h2>
              <ul className="grid gap-4">
                {r!.memories.map((m) => (
                  <li key={m.id} className="border-line border-t pt-3">
                    <p className="own text-[1.03em]!">{m.text}</p>
                    <p className="text-faint text-[13px]">{m.confidence !== null && `Confidence ${percent(m.confidence)}`}</p>
                  </li>
                ))}
              </ul>
            </aside>
          )}
        </div>
      )}
    </>
  )
}

function HitCard({ hit: h }: { hit: Hit }) {
  const why = [
    h.vector_rank ? `number ${h.vector_rank} by meaning` : null,
    h.keyword_rank ? `number ${h.keyword_rank} by exact words` : null,
  ].filter(Boolean).join(', ')
  return (
    <li className="panel hover:border-line-strong relative px-5 py-4 transition-colors">
      <p className="text-soft mb-1.5 text-sm">
        <Link to={`/knowledge/${h.document_id}?passage=${h.id}`} className="text-ink font-medium after:absolute after:inset-0">{h.title}</Link>
        {h.heading && `, ${h.heading}`}
        {h.page && `, page ${h.page}`}
      </p>
      <p className="own line-clamp-5">{h.text}</p>
      <p className="text-faint mt-2 text-[13px]">{why && why[0].toUpperCase() + why.slice(1)}</p>
    </li>
  )
}
