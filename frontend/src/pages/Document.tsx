import { useQuery, useQueryClient } from '@tanstack/react-query'
import clsx from 'clsx'
import { ArrowLeft, Download, Loader2, Pencil, RefreshCw, ShieldAlert, Trash2, TriangleAlert } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { MemoryCard } from '../components/MemoryCard'
import { Button, Confirm, Empty, Failure, Field, IconButton, Loading, Modal, Tabs, Tag, useToast } from '../components/ui'
import { api } from '../lib/api'
import { bytes, date, number, plural } from '../lib/format'
import type { Doc, Memory, Passage, RelatedDoc } from '../lib/types'

export default function DocumentPage() {
  const { id = '' } = useParams()
  const [params] = useSearchParams()
  const passage = params.get('passage')
  const [tab, setTab] = useState<'text' | 'memories' | 'related' | 'versions'>('text')
  const [dialog, setDialog] = useState<'edit' | 'delete' | null>(null)
  const client = useQueryClient()
  const navigate = useNavigate()
  const toast = useToast()
  const doc = useQuery({
    queryKey: ['documents', id],
    queryFn: () => api.get<Doc>(`/documents/${id}`),
    refetchInterval: (q) => (['queued', 'processing'].includes(q.state.data?.status ?? '') ? 1500 : false),
  })
  const ready = doc.data?.status === 'ready'
  const passages = useQuery({ queryKey: ['chunks', id], enabled: ready, queryFn: () => api.get<Passage[]>(`/documents/${id}/chunks`) })
  const memories = useQuery({
    queryKey: ['memories', 'doc', id],
    enabled: ready,
    queryFn: () => api.get<{ items: Memory[]; total: number }>(`/memories?document_id=${id}&status=all&limit=100`),
  })
  const related = useQuery({ queryKey: ['related', id], enabled: ready, queryFn: () => api.get<RelatedDoc[]>(`/documents/${id}/related`) })
  const versions = useQuery({ queryKey: ['versions', id], enabled: ready, queryFn: () => api.get<Doc[]>(`/documents/${id}/versions`) })

  if (doc.isPending) return <Loading />
  if (doc.isError) return <Failure error={doc.error} />
  const d = doc.data
  const working = d.status === 'queued' || d.status === 'processing'
  const attempt = async (fn: () => Promise<unknown>) => {
    try {
      await fn()
    } catch (e) {
      toast((e as Error).message, 'error')
    }
  }

  return (
    <>
      <Link to="/knowledge" className="text-soft hover:text-ink mb-4 inline-flex items-center gap-1.5"><ArrowLeft size={16} /> My Knowledge</Link>
      <header className="mb-6 flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0 max-w-3xl">
          <h1 className="text-[28px] leading-tight font-semibold tracking-tight wrap-anywhere">{d.title}</h1>
          <p className="text-faint mt-1.5">
            {d.file_type.toUpperCase()}, {bytes(d.size_bytes)}, {number(d.word_count)} words
            {d.meta.pages ? `, ${plural(d.meta.pages, 'page')}` : ''}. Added {date(d.created_at)}
            {!d.is_current && '. This is an earlier version'}
          </p>
          {d.tags.length > 0 && <div className="mt-3 flex flex-wrap gap-1.5">{d.tags.map((t) => <Tag key={t}>{t}</Tag>)}</div>}
        </div>
        <div className="flex">
          <IconButton icon={Pencil} label="Edit title and tags" onClick={() => setDialog('edit')} />
          <IconButton icon={Download} label="Download the original" onClick={() => attempt(() => api.download(`/documents/${id}/file`, d.filename))} />
          <IconButton icon={RefreshCw} label="Read it again" disabled={working} onClick={() => attempt(async () => { await api.post(`/documents/${id}/reprocess`); await client.invalidateQueries() })} />
          <IconButton icon={Trash2} label="Delete" onClick={() => setDialog('delete')} />
        </div>
      </header>

      {working && <p role="status" className="panel flex items-center gap-3 px-5 py-4"><Loader2 size={17} className="animate-spin" /> Reading it, picking out what to remember and linking its concepts</p>}
      {d.status === 'failed' && <p role="alert" className="panel flex items-center gap-3 px-5 py-4"><TriangleAlert size={17} className="text-critical-ink shrink-0" /> {d.error}</p>}
      {ready && (
        <>
          {d.summary && <p className="own mb-6 max-w-3xl text-[1.25em]!">{d.summary}</p>}
          {Boolean(d.meta.flagged_passages) && (
            <p className="panel mb-6 flex gap-3 px-5 py-4">
              <ShieldAlert size={18} className="text-warning mt-0.5 shrink-0" />
              <span>{plural(d.meta.flagged_passages!, 'passage')} in this document {d.meta.flagged_passages === 1 ? 'reads' : 'read'} like instructions to an AI. The assistant never follows text found in documents, and leaves these passages out of its answers.</span>
            </p>
          )}
          {d.meta.near_duplicate_of && (
            <p className="text-soft mb-6">Very similar to <Link className="text-accent hover:underline" to={`/knowledge/${d.meta.near_duplicate_of.id}`}>{d.meta.near_duplicate_of.title}</Link></p>
          )}
          <Tabs
            label="Document sections"
            value={tab}
            onChange={setTab}
            items={[
              { value: 'text', label: 'Text' },
              { value: 'memories', label: 'Memories', count: memories.data?.total },
              { value: 'related', label: 'Connections', count: related.data?.length },
              { value: 'versions', label: 'Versions', count: versions.data?.length },
            ]}
          />
          {tab === 'text' && (passages.data ? <Passages items={passages.data} target={passage} /> : <Loading />)}
          {tab === 'memories' && (
            <div className="grid gap-3">
              {memories.data?.items.map((m) => <MemoryCard key={m.id} memory={m} />)}
              {memories.data?.total === 0 && <Empty icon={Pencil} title="Nothing here stood out as worth remembering">You can still search and ask about the text.</Empty>}
            </div>
          )}
          {tab === 'related' && (
            <div className="grid gap-3">
              {related.data?.map((r) => (
                <article key={r.document_id} className="panel px-5 py-4">
                  <Link to={`/knowledge/${r.document_id}`} className="font-semibold hover:underline">{r.title}</Link>
                  <div className="text-soft mt-2 grid gap-4 md:grid-cols-2">
                    <p className="own line-clamp-4"><span className="text-faint block font-sans text-[13px]">Here</span>{r.excerpt}</p>
                    <p className="own line-clamp-4"><span className="text-faint block font-sans text-[13px]">There</span>{r.their_excerpt}</p>
                  </div>
                  {r.shared.length > 0 && <div className="mt-3 flex flex-wrap items-center gap-1.5"><span className="text-faint text-[13px]">Both mention</span>{r.shared.map((s) => <Tag key={s}>{s}</Tag>)}</div>}
                </article>
              ))}
              {related.data?.length === 0 && <Empty icon={RefreshCw} title="No connections yet">Related documents show up here as your library grows.</Empty>}
            </div>
          )}
          {tab === 'versions' && (
            <ul className="panel divide-line divide-y">
              {versions.data?.map((v) => (
                <li key={v.id} className="flex items-center justify-between gap-4 px-5 py-3.5">
                  <Link to={`/knowledge/${v.id}`} className="font-medium hover:underline">Version {v.version}</Link>
                  <span className="text-faint text-sm">{date(v.created_at)}, {number(v.word_count)} words{v.is_current && ', current'}</span>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
      {dialog === 'edit' && <EditDocument doc={d} onClose={() => setDialog(null)} />}
      {dialog === 'delete' && (
        <Confirm
          title="Delete this document?"
          body="Its text, original file and the memories that came only from it are deleted for good. This cannot be undone."
          action="Delete document"
          onClose={() => setDialog(null)}
          onConfirm={async () => {
            await api.del(`/documents/${id}`)
            toast('Document deleted')
            navigate('/knowledge')
            client.removeQueries({ queryKey: ['documents', id] })
            client.invalidateQueries()
          }}
        />
      )}
    </>
  )
}

function Passages({ items, target }: { items: Passage[]; target: string | null }) {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    ref.current?.scrollIntoView({ block: 'center' })
  }, [target])
  return (
    <div className="max-w-3xl">
      {items.map((p, i) => (
        <section key={p.id} ref={p.id === target ? ref : undefined} className={clsx('-mx-4 rounded-xl px-4 py-2.5', p.id === target && 'bg-accent-deep')}>
          {p.heading && p.heading !== items[i - 1]?.heading && <h2 className="mt-3 mb-2 text-lg font-semibold">{p.heading}</h2>}
          {p.flagged && <p className="text-soft mb-1 flex items-center gap-1.5 text-sm"><ShieldAlert size={14} className="text-warning" /> Left out of answers: reads like instructions to an AI</p>}
          <p className="own whitespace-pre-line">{p.text}</p>
          {p.page && p.page !== items[i - 1]?.page && <p className="text-faint mt-1 text-[13px]">Page {p.page}</p>}
        </section>
      ))}
    </div>
  )
}

function EditDocument({ doc, onClose }: { doc: Doc; onClose: () => void }) {
  const [busy, setBusy] = useState(false)
  const client = useQueryClient()
  const toast = useToast()
  return (
    <Modal title="Edit document" onClose={onClose}>
      <form
        className="grid gap-4"
        onSubmit={async (e) => {
          e.preventDefault()
          const f = new FormData(e.currentTarget)
          setBusy(true)
          try {
            await api.patch(`/documents/${doc.id}`, { title: f.get('title'), tags: String(f.get('tags')).split(',').map((t) => t.trim()).filter(Boolean) })
            await client.invalidateQueries()
            onClose()
          } catch (x) {
            toast((x as Error).message, 'error')
            setBusy(false)
          }
        }}
      >
        <Field label="Title">{(i) => <input id={i} name="title" className="field" required maxLength={300} defaultValue={doc.title} />}</Field>
        <Field label="Tags" hint="Separate with commas">{(i) => <input id={i} name="tags" className="field" defaultValue={doc.tags.join(', ')} />}</Field>
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" tone="solid" busy={busy}>Save changes</Button>
        </div>
      </form>
    </Modal>
  )
}
