import { useQueryClient } from '@tanstack/react-query'
import clsx from 'clsx'
import { Check, FileUp, Loader2, TriangleAlert } from 'lucide-react'
import { useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, ApiError } from '../lib/api'
import type { Doc } from '../lib/types'
import { Button, Field, Modal, useToast } from './ui'

const ACCEPT = '.pdf,.docx,.txt,.md,.markdown,.csv'

interface Item {
  key: string
  name: string
  state: 'sending' | 'sent' | 'failed'
  message?: string
  existing?: string
}

export function UploadArea({ tags = '' }: { tags?: string }) {
  const input = useRef<HTMLInputElement>(null)
  const [over, setOver] = useState(false)
  const [items, setItems] = useState<Item[]>([])
  const client = useQueryClient()

  const add = async (files: File[]) => {
    const batch = files.map((file) => ({ file, key: crypto.randomUUID() }))
    setItems((x) => [...batch.map((b) => ({ key: b.key, name: b.file.name, state: 'sending' as const })), ...x])
    for (const { file, key } of batch) {
      const set = (change: Partial<Item>) =>
        setItems((x) => x.map((i) => (i.key === key ? { ...i, ...change } : i)))
      try {
        const doc = await api.upload<Doc>(file, tags)
        set({ state: 'sent', message: doc.version > 1 ? `Saved as version ${doc.version}` : 'Saved, now being read' })
      } catch (e) {
        const existing = e instanceof ApiError ? (e.body.document_id as string | undefined) : undefined
        set({ state: 'failed', message: (e as Error).message, existing })
      }
      client.invalidateQueries({ queryKey: ['documents'] })
      client.invalidateQueries({ queryKey: ['dashboard'] })
    }
  }

  return (
    <div>
      <div
        onDragOver={(e) => {
          e.preventDefault()
          setOver(true)
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => {
          e.preventDefault()
          setOver(false)
          add([...e.dataTransfer.files])
        }}
        className={clsx(
          'grid justify-items-center rounded-2xl border border-dashed px-6 py-10 text-center transition-colors',
          over ? 'border-accent bg-accent-deep/40' : 'border-line-strong',
        )}
      >
        <FileUp size={26} strokeWidth={1.5} className="text-faint" />
        <p className="mt-3 text-lg font-semibold">Drop files here</p>
        <p className="text-soft mb-4">PDF, Word, text, Markdown or CSV</p>
        <Button tone="solid" onClick={() => input.current?.click()}>
          Choose files
        </Button>
        <input
          ref={input}
          type="file"
          multiple
          accept={ACCEPT}
          aria-label="Choose files to add"
          className="sr-only"
          tabIndex={-1}
          onChange={(e) => {
            add([...(e.target.files ?? [])])
            e.target.value = ''
          }}
        />
      </div>
      {items.length > 0 && (
        <ul className="mt-4 grid gap-2" aria-live="polite">
          {items.map((i) => (
            <li key={i.key} className="flex items-start gap-3">
              <span className="mt-1">
                {i.state === 'sending' ? (
                  <Loader2 size={16} className="animate-spin" />
                ) : i.state === 'sent' ? (
                  <Check size={16} className="text-accent" />
                ) : (
                  <TriangleAlert size={16} className="text-critical-ink" />
                )}
              </span>
              <span className="min-w-0">
                <span className="block truncate">{i.name}</span>
                <span className="text-soft text-sm">
                  {i.message ?? 'Uploading'}{' '}
                  {i.existing && (
                    <Link to={`/knowledge/${i.existing}`} className="text-accent hover:underline">
                      Open it
                    </Link>
                  )}
                </span>
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

export function UploadModal({ onClose }: { onClose: () => void }) {
  const [tags, setTags] = useState('')
  return (
    <Modal title="Add documents" onClose={onClose} wide>
      <div className="grid gap-5">
        <Field label="Tags" hint="Optional. Separate with commas. Applied to the files you add next.">
          {(id) => <input id={id} className="field" value={tags} onChange={(e) => setTags(e.target.value)} />}
        </Field>
        <UploadArea tags={tags} />
      </div>
    </Modal>
  )
}

export function NoteModal({ onClose }: { onClose: () => void }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const client = useQueryClient()
  const toast = useToast()
  return (
    <Modal title="Write a note" onClose={onClose} wide>
      <form
        className="grid gap-4"
        onSubmit={async (e) => {
          e.preventDefault()
          const f = new FormData(e.currentTarget)
          setBusy(true)
          setError('')
          try {
            await api.post('/documents/note', {
              title: f.get('title'),
              text: f.get('text'),
              tags: String(f.get('tags')).split(',').map((t) => t.trim()).filter(Boolean),
            })
            toast('Note saved')
            client.invalidateQueries()
            onClose()
          } catch (x) {
            setError((x as Error).message)
            setBusy(false)
          }
        }}
      >
        <Field label="Title">{(id) => <input id={id} name="title" className="field" required maxLength={300} />}</Field>
        <Field label="Note" hint="Markdown headings are kept as sections.">
          {(id) => <textarea id={id} name="text" rows={9} className="field own" required />}
        </Field>
        <Field label="Tags">{(id) => <input id={id} name="tags" className="field" placeholder="Separate with commas" />}</Field>
        {error && <p role="alert" className="text-critical-ink">{error}</p>}
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" tone="solid" busy={busy}>Save note</Button>
        </div>
      </form>
    </Modal>
  )
}
