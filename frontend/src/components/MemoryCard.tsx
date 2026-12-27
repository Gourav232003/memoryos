import { useQueryClient } from '@tanstack/react-query'
import clsx from 'clsx'
import { Archive, ChevronDown, Pencil, Pin, RotateCcw, Trash2, TriangleAlert } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../lib/api'
import { ago, percent, plural } from '../lib/format'
import type { Memory, MemoryKind } from '../lib/types'
import { Button, Confidence, Confirm, Field, IconButton, Modal, Select, Tag, useToast } from './ui'

const KINDS: [MemoryKind, string][] = [
  ['fact', 'Fact'],
  ['definition', 'Definition'],
  ['event', 'Event'],
  ['preference', 'About you'],
  ['note', 'Note'],
]
export const kindLabel = (k: string) => KINDS.find(([v]) => v === k)?.[1] ?? k

export function MemoryCard({
  memory: m,
  selected,
  onSelect,
  actions = true,
}: {
  memory: Memory
  selected?: boolean
  onSelect?: (on: boolean) => void
  actions?: boolean
}) {
  const [open, setOpen] = useState(false)
  const [dialog, setDialog] = useState<'edit' | 'delete' | null>(null)
  const client = useQueryClient()
  const toast = useToast()
  const changed = () => client.invalidateQueries()
  const patch = async (body: Partial<Memory>, done: string) => {
    try {
      await api.patch(`/memories/${m.id}`, body)
      toast(done)
      await changed()
    } catch (e) {
      toast((e as Error).message, 'error')
    }
  }

  return (
    <article className={clsx('panel px-5 py-4', selected && 'border-accent!', m.status === 'outdated' && 'bg-ground!')}>
      <div className="flex items-start gap-3">
        {onSelect && (
          <input
            type="checkbox"
            aria-label="Select this memory"
            checked={selected}
            onChange={(e) => onSelect(e.target.checked)}
            className="accent-accent mt-1.5 size-4 shrink-0"
          />
        )}
        <div className="min-w-0 flex-1">
          <p className={clsx('own', m.status === 'outdated' && 'text-faint line-through decoration-1')}>{m.content}</p>
          <div className="text-faint mt-2.5 flex flex-wrap items-center gap-x-4 gap-y-1.5 text-[13px]">
            <span>
              {kindLabel(m.kind)}
              {m.event_date && `, ${m.event_date}`}
            </span>
            <Confidence value={m.confidence} />
            <span title="How much this memory matters: salience, breadth of sources, links and use">
              Importance {percent(m.importance)}
            </span>
            {m.access_count > 0 && <span>Used in {plural(m.access_count, 'answer')}</span>}
            <span>{ago(m.created_at)}</span>
            {m.contradicted && (
              <Link to="/discoveries?tab=contradictions" className="text-ink inline-flex items-center gap-1.5">
                <TriangleAlert size={14} className="text-warning" /> Contradicted
              </Link>
            )}
          </div>
          {m.status_reason && <p className="text-soft mt-2 text-sm">{m.status_reason}</p>}
          <button
            type="button"
            aria-expanded={open}
            onClick={() => setOpen(!open)}
            className="text-soft hover:text-ink mt-2.5 inline-flex items-center gap-1 text-sm"
          >
            <ChevronDown size={15} className={clsx('transition-transform', open && 'rotate-180')} />
            {m.evidence.length ? plural(m.evidence.length, 'source') : 'Written by you'}
          </button>
          {open && (
            <div className="mt-3 grid gap-3">
              {m.evidence.map((e, i) => (
                <blockquote key={i} className="border-line-strong border-l pl-4">
                  <p className="own text-soft text-[1.02em]!">{e.excerpt}</p>
                  <footer className="text-faint mt-1 text-sm">
                    {e.document_id ? (
                      <Link to={`/knowledge/${e.document_id}${e.chunk_id ? `?passage=${e.chunk_id}` : ''}`} className="text-accent hover:underline">
                        {e.document_title}
                      </Link>
                    ) : (
                      'Something you said to the assistant'
                    )}
                    {!e.current && ' (an earlier version)'}
                  </footer>
                </blockquote>
              ))}
              {m.entities.length > 0 && (
                <div className="flex flex-wrap gap-1.5">
                  {m.entities.map((e) => (
                    <Link key={e.id} to={`/graph?focus=${e.id}`}>
                      <Tag>{e.name}</Tag>
                    </Link>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
        {actions && (
          <div className="-mt-1 -mr-2 flex shrink-0 flex-col sm:flex-row">
            <IconButton
              icon={Pin}
              label={m.pinned ? 'Unpin' : 'Pin'}
              className={m.pinned ? 'text-accent!' : ''}
              onClick={() => patch({ pinned: !m.pinned }, m.pinned ? 'Unpinned' : 'Pinned')}
            />
            <IconButton icon={Pencil} label="Edit" onClick={() => setDialog('edit')} />
            {m.status === 'active' ? (
              <IconButton icon={Archive} label="Mark as outdated" onClick={() => patch({ status: 'outdated' }, 'Marked as outdated')} />
            ) : (
              <IconButton icon={RotateCcw} label="Restore" onClick={() => patch({ status: 'active' }, 'Restored')} />
            )}
            <IconButton icon={Trash2} label="Delete" onClick={() => setDialog('delete')} />
          </div>
        )}
      </div>
      {dialog === 'edit' && <MemoryEditor memory={m} onClose={() => setDialog(null)} />}
      {dialog === 'delete' && (
        <Confirm
          title="Delete this memory?"
          body="It will no longer be used in answers. The document it came from is not affected."
          action="Delete memory"
          onClose={() => setDialog(null)}
          onConfirm={async () => {
            await api.del(`/memories/${m.id}`)
            toast('Memory deleted')
            await changed()
          }}
        />
      )}
    </article>
  )
}

export function MemoryEditor({ memory, onClose }: { memory?: Memory; onClose: () => void }) {
  const [content, setContent] = useState(memory?.content ?? '')
  const [kind, setKind] = useState<string>(memory?.kind ?? 'note')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const client = useQueryClient()
  const toast = useToast()
  return (
    <Modal title={memory ? 'Edit memory' : 'New memory'} onClose={onClose}>
      <form
        className="grid gap-4"
        onSubmit={async (e) => {
          e.preventDefault()
          setBusy(true)
          setError('')
          try {
            if (memory) await api.patch(`/memories/${memory.id}`, { content, kind })
            else await api.post('/memories', { content, kind })
            toast(memory ? 'Memory updated' : 'Memory added')
            onClose()
            await client.invalidateQueries()
          } catch (x) {
            setError((x as Error).message)
            setBusy(false)
          }
        }}
      >
        <Field
          label="What should be remembered?"
          hint={memory?.evidence.length ? 'If you change the wording, its source excerpts are removed and it counts as your own statement.' : undefined}
        >
          {(id) => (
            <textarea
              id={id}
              autoFocus
              rows={4}
              required
              minLength={3}
              maxLength={2000}
              value={content}
              onChange={(e) => setContent(e.target.value)}
              className="field own"
            />
          )}
        </Field>
        <Select label="Kind" value={kind} onChange={setKind} options={KINDS} />
        {error && <p role="alert" className="text-critical-ink">{error}</p>}
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" tone="solid" busy={busy}>
            {memory ? 'Save changes' : 'Add memory'}
          </Button>
        </div>
      </form>
    </Modal>
  )
}
