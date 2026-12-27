import { useQuery, useQueryClient } from '@tanstack/react-query'
import clsx from 'clsx'
import { motion } from 'framer-motion'
import { ArrowUp, BookmarkCheck, Check, History, Loader2, Plus, ShieldCheck, Square, Trash2, TriangleAlert, X } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { Confirm, Failure, IconButton, Loading, useToast } from '../components/ui'
import { parseAnswer } from '../lib/answer'
import { api } from '../lib/api'
import { ago, duration, percent, plural } from '../lib/format'
import type { Conversation, Message, Source, Topic } from '../lib/types'

type Stage = 'searching' | 'writing' | 'checking'
type Event =
  | { type: 'conversation'; id: string }
  | { type: 'status'; stage: Stage }
  | { type: 'sources'; sources: Source[] }
  | { type: 'answer'; message: Message }
  | { type: 'error'; detail: string }

const STAGES: Record<Stage, string> = {
  searching: 'Looking through your sources',
  writing: 'Writing from what was found',
  checking: 'Checking each sentence against its source',
}

export default function Assistant() {
  const { id } = useParams()
  const [params, setParams] = useSearchParams()
  const navigate = useNavigate()
  const client = useQueryClient()
  const toast = useToast()
  const [draft, setDraft] = useState('')
  const [pending, setPending] = useState<{ question: string; stage: Stage; sources: Source[] } | null>(null)
  const [error, setError] = useState<{ text: string; question: string } | null>(null)
  const [picked, setPicked] = useState<{ message: string; n: number } | null>(null)
  const [history, setHistory] = useState(false)
  const [deleting, setDeleting] = useState<Conversation | null>(null)
  const abort = useRef<AbortController | null>(null)
  const end = useRef<HTMLDivElement>(null)

  const conversations = useQuery({ queryKey: ['conversations'], queryFn: () => api.get<Conversation[]>('/conversations') })
  const current = useQuery({
    queryKey: ['conversation', id],
    enabled: Boolean(id),
    queryFn: () => api.get<{ messages: Message[] }>(`/conversations/${id}`),
  })
  const messages = id ? (current.data?.messages ?? []) : []

  const ask = useCallback(
    async (question: string) => {
      const q = question.trim()
      if (!q || abort.current) return
      const control = new AbortController()
      abort.current = control
      setDraft('')
      setError(null)
      setPending({ question: q, stage: 'searching', sources: [] })
      let conversation = id
      try {
        await api.stream<Event>(
          '/assistant/ask',
          { question: q, conversation_id: id ?? null },
          (e) => {
            if (e.type === 'conversation') conversation = e.id
            else if (e.type === 'status') setPending((p) => p && { ...p, stage: e.stage })
            else if (e.type === 'sources') setPending((p) => p && { ...p, sources: e.sources })
            else if (e.type === 'error') throw new Error(e.detail)
          },
          control.signal,
        )
        await client.invalidateQueries({ queryKey: ['conversation', conversation] })
        if (conversation !== id) navigate(`/assistant/${conversation}`, { replace: true })
        client.invalidateQueries({ predicate: (x) => x.queryKey[0] !== 'conversation' })
      } catch (e) {
        if (!control.signal.aborted) setError({ text: (e as Error).message, question: q })
        else setDraft(q)
      } finally {
        abort.current = null
        setPending(null)
      }
    },
    [id, client, navigate],
  )

  // A question passed in the address (from the dashboard or the palette) is asked once.
  const incoming = params.get('q')
  useEffect(() => {
    if (!incoming) return
    const t = setTimeout(() => {
      setParams({}, { replace: true })
      void ask(incoming)
    })
    return () => clearTimeout(t)
  }, [incoming, ask, setParams])

  // Braces matter: newer browsers return a promise here, which is not a clean-up function.
  useEffect(() => {
    end.current?.scrollIntoView({ block: 'end', behavior: 'smooth' })
  }, [messages.length, pending?.stage, error])

  const active = picked && messages.find((m) => m.id === picked.message)
  const empty = !messages.length && !pending && !error && !(id && current.isPending)

  return (
    <div className="flex min-h-0 flex-1">
      <aside
        className={clsx(
          'border-line bg-ground w-64 shrink-0 flex-col border-r p-3 xl:flex',
          history ? 'fixed inset-y-0 left-0 z-40 flex shadow-2xl shadow-black' : 'hidden',
        )}
        aria-label="Conversations"
      >
        <div className="mb-3 flex items-center gap-2">
          <Link to="/assistant" onClick={() => { setPicked(null); setHistory(false) }} className="border-line bg-raised hover:border-line-strong flex h-10 flex-1 items-center gap-2 rounded-lg border px-3 font-medium"><Plus size={16} /> New question</Link>
          {history && <IconButton icon={X} label="Close conversations" onClick={() => setHistory(false)} />}
        </div>
        <ul className="min-h-0 flex-1 overflow-y-auto">
          {conversations.data?.map((c) => (
            <li key={c.id} className={clsx('group flex items-center rounded-lg', c.id === id ? 'bg-raised' : 'hover:bg-raised/60')}>
              <Link to={`/assistant/${c.id}`} onClick={() => { setPicked(null); setHistory(false) }} className="min-w-0 flex-1 px-3 py-2">
                <span className="block truncate">{c.title}</span>
                <span className="text-faint text-[13px]">{ago(c.updated_at)}</span>
              </Link>
              <IconButton icon={Trash2} label={`Delete ${c.title}`} onClick={() => setDeleting(c)} className="opacity-0 group-focus-within:opacity-100 group-hover:opacity-100 focus:opacity-100 [@media(hover:none)]:opacity-100" />
            </li>
          ))}
        </ul>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <div className="flex items-center justify-between px-4 pt-3 xl:hidden">
          <IconButton icon={History} label="Conversations" onClick={() => setHistory(true)} />
          <Link to="/assistant" aria-label="New question" className="text-faint hover:text-ink grid size-9 place-items-center"><Plus size={18} /></Link>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto px-4 sm:px-8">
          {empty ? (
            <Start onAsk={ask} />
          ) : (
            <div className="mx-auto grid max-w-3xl gap-9 py-8">
              <h1 className="sr-only">AI Assistant</h1>
              {id && current.isPending && !pending && <Loading />}
              {current.isError && <Failure error={current.error} />}
              {messages.map((m) =>
                m.role === 'user' ? (
                  <h2 key={m.id} className="text-2xl leading-snug font-semibold tracking-tight wrap-anywhere">{m.content}</h2>
                ) : (
                  <Answer key={m.id} message={m} picked={picked?.message === m.id ? picked.n : null} onPick={(n) => setPicked({ message: m.id, n })} />
                ),
              )}
              {pending && (
                <motion.div initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }}>
                  <h2 className="text-2xl leading-snug font-semibold tracking-tight wrap-anywhere">{pending.question}</h2>
                  <ol className="mt-5 grid gap-2" role="status">
                    {(Object.keys(STAGES) as Stage[]).map((s, i, all) => {
                      const at = all.indexOf(pending.stage)
                      if (i > at) return null
                      return (
                        <li key={s} className={clsx('flex items-center gap-2.5', i < at ? 'text-faint' : 'text-soft')}>
                          {i < at ? <Check size={16} /> : <Loader2 size={16} className="animate-spin" />}
                          {STAGES[s]}
                          {s === 'searching' && i < at && pending.sources.length > 0 && `, ${plural(pending.sources.length, 'passage')} found`}
                        </li>
                      )
                    })}
                  </ol>
                </motion.div>
              )}
              {error && <Failure error={new Error(error.text)} retry={() => ask(error.question)} />}
              <div ref={end} />
            </div>
          )}
        </div>
        <form
          onSubmit={(e) => { e.preventDefault(); void ask(draft) }}
          className="mx-auto w-full max-w-3xl px-4 pt-2 pb-4 sm:pb-6"
        >
          <div className="bg-panel border-line-strong focus-within:border-accent flex items-end gap-2 rounded-2xl border p-2 pl-4">
            <textarea
              aria-label="Your question"
              rows={1}
              value={draft}
              maxLength={2000}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                  e.preventDefault()
                  void ask(draft)
                }
              }}
              placeholder="Ask about anything you have saved"
              className="placeholder:text-faint field-sizing-content max-h-40 min-h-10 min-w-0 flex-1 resize-none bg-transparent py-2 outline-none"
            />
            {pending ? (
              <button type="button" aria-label="Stop" onClick={() => abort.current?.abort()} className="bg-raised grid size-10 shrink-0 place-items-center rounded-xl"><Square size={15} /></button>
            ) : (
              <button type="submit" aria-label="Ask" disabled={!draft.trim()} className="bg-ink text-ground grid size-10 shrink-0 place-items-center rounded-xl disabled:opacity-30"><ArrowUp size={18} /></button>
            )}
          </div>
        </form>
      </div>

      {active && picked && active.sources[picked.n - 1] && <SourcePanel source={active.sources[picked.n - 1]} n={picked.n} checks={active.meta.checks ?? []} onClose={() => setPicked(null)} />}
      {deleting && (
        <Confirm title="Delete this conversation?" body="Its questions and answers are deleted for good. Things you asked to be remembered stay in AI Memory." action="Delete conversation" onClose={() => setDeleting(null)}
          onConfirm={async () => {
            await api.del(`/conversations/${deleting.id}`)
            toast('Conversation deleted')
            if (deleting.id === id) navigate('/assistant')
            client.invalidateQueries({ queryKey: ['conversations'] })
          }}
        />
      )}
    </div>
  )
}

function Start({ onAsk }: { onAsk: (q: string) => void }) {
  const topics = useQuery({ queryKey: ['topics'], queryFn: () => api.get<Topic[]>('/discoveries/topics') })
  const [a, b] = topics.data ?? []
  const ideas = [
    a && `What do I know about ${a.label.toLowerCase()}?`,
    b && `Which of my documents cover ${b.label.toLowerCase()}?`,
    'What topics have I discussed most frequently?',
    'What did I add last week?',
  ].filter((x): x is string => Boolean(x))
  return (
    <div className="mx-auto grid h-full max-w-3xl content-center py-10">
      <h1 className="text-3xl font-semibold tracking-tight">Ask your past</h1>
      <p className="text-soft mt-2 max-w-xl text-lg">Answers use only your own documents, memories and earlier conversations. Every statement links to where it came from, and if the answer is not there, you will be told.</p>
      <ul className="mt-8">
        {ideas.map((q) => (
          <li key={q} className="border-line border-t last:border-b"><button type="button" onClick={() => onAsk(q)} className="own hover:text-accent w-full py-3.5 text-left">{q}</button></li>
        ))}
      </ul>
    </div>
  )
}

function Answer({ message: m, picked, onPick }: { message: Message; picked: number | null; onPick: (n: number) => void }) {
  const [explain, setExplain] = useState(false)
  const checks = m.meta.checks ?? []
  const used = new Set([...m.content.matchAll(/\[(\d+)\]/g)].map((x) => Number(x[1])))
  const lines = parseAnswer(m.content)
  return (
    <article>
      <div className="grid gap-2.5 text-[17px] leading-relaxed">
        {lines.map((line, i) => (
          <p key={i} className={clsx(line.bullet && 'relative pl-5 before:absolute before:left-1 before:text-faint before:content-["•"]', m.meta.abstained && 'text-soft')}>
            {line.pieces.map((p, j) =>
              'cite' in p ? (
                <button
                  key={j}
                  type="button"
                  aria-label={`Source ${p.cite}: ${m.sources[p.cite - 1]?.title ?? ''}`}
                  aria-pressed={picked === p.cite}
                  onClick={() => onPick(p.cite)}
                  className={clsx('mx-0.5 inline-grid h-5 min-w-5 -translate-y-px place-items-center rounded-md px-1 align-middle text-xs font-semibold tabular-nums', picked === p.cite ? 'bg-accent text-ground' : 'bg-accent-deep text-accent hover:bg-[#2a4a68]')}
                >
                  {p.cite}
                </button>
              ) : (
                <span key={j}>{p.text}</span>
              ),
            )}
          </p>
        ))}
      </div>
      {m.meta.notice && <p className="text-soft mt-4 flex gap-2.5"><TriangleAlert size={17} className="text-warning mt-0.5 shrink-0" /> {m.meta.notice}</p>}
      {Boolean(m.meta.remembered?.length) && (
        <p className="text-soft mt-4 flex gap-2.5"><BookmarkCheck size={17} className="text-accent mt-0.5 shrink-0" /><span>Remembered: {m.meta.remembered!.join(' ')} <Link to="/memory" className="text-accent hover:underline">Review</Link></span></p>
      )}
      {used.size > 0 && (
        <ul className="mt-5 flex flex-wrap gap-2">
          {m.sources.map((s, i) =>
            used.has(i + 1) ? (
              <li key={i} className="max-w-full"><button type="button" onClick={() => onPick(i + 1)} className={clsx('bg-panel flex max-w-full items-center gap-2 rounded-lg border px-3 py-1.5 text-left text-sm sm:max-w-80', picked === i + 1 ? 'border-accent' : 'border-line hover:border-line-strong')}><span className="text-accent font-semibold tabular-nums">{i + 1}</span><span className="truncate">{s.title}</span></button></li>
            ) : null,
          )}
        </ul>
      )}
      {checks.length > 0 && (
        <div className="mt-4">
          <button type="button" aria-expanded={explain} onClick={() => setExplain(!explain)} className="text-soft hover:text-ink inline-flex items-center gap-2 text-sm">
            <ShieldCheck size={16} className="text-accent" /> How this answer was checked
          </button>
          {explain && (
            <div className="panel mt-3 px-5 py-4">
              <p className="text-soft">
                {plural(m.sources.length, 'passage')} retrieved, {used.size} used. Each sentence was compared with its source
                {m.meta.latency_ms ? `. Took ${duration(m.meta.latency_ms)}` : ''}.
              </p>
              <ul className="divide-line mt-3 divide-y">
                {checks.map((c, i) => (
                  <li key={i} className="flex gap-3 py-2.5">
                    {c.supported ? <Check size={16} className="text-accent mt-1 shrink-0" /> : <X size={16} className="text-critical-ink mt-1 shrink-0" />}
                    <span className="flex-1">{c.text}</span>
                    <span className="text-faint shrink-0 text-sm">{c.supported ? `Supported, ${percent(c.score)}` : 'Not supported'}</span>
                  </li>
                ))}
              </ul>
              {Boolean(m.meta.removed?.length) && (
                <p className="text-soft mt-3">Left out because no source backed it: {m.meta.removed!.join(' ')}</p>
              )}
            </div>
          )}
        </div>
      )}
    </article>
  )
}

const KINDS = { chunk: 'From a document', memory: 'From your memories', message: 'From an earlier conversation' }

function SourcePanel({ source: s, n, checks, onClose }: { source: Source; n: number; checks: NonNullable<Message['meta']['checks']>; onClose: () => void }) {
  const backed = checks.filter((c) => c.supported && c.source === n - 1)
  const to = s.document_id
    ? `/knowledge/${s.document_id}${s.kind === 'chunk' ? `?passage=${s.id}` : ''}`
    : s.conversation_id ? `/assistant/${s.conversation_id}` : null
  return (
    <aside aria-label={`Source ${n}`} className="border-line bg-panel fixed inset-x-0 bottom-0 z-40 max-h-[70dvh] overflow-y-auto rounded-t-2xl border-t p-5 lg:static lg:z-auto lg:max-h-none lg:w-96 lg:shrink-0 lg:rounded-none lg:border-t-0 lg:border-l">
      <div className="flex items-start justify-between gap-3">
        <div>
          <p className="text-faint text-sm">{KINDS[s.kind]}</p>
          <h2 className="text-lg leading-snug font-semibold">{s.title}</h2>
          <p className="text-soft text-sm">{[s.heading, s.page && `Page ${s.page}`].filter(Boolean).join(', ')}</p>
        </div>
        <IconButton icon={X} label="Close source" onClick={onClose} />
      </div>
      <blockquote className="own mt-4 whitespace-pre-line">{s.excerpt}</blockquote>
      <dl className="text-soft mt-5 grid gap-1 text-sm">
        <div className="flex justify-between"><dt>Relevance to your question</dt><dd className="text-ink">{percent(s.score)}</dd></div>
        {s.confidence !== null && <div className="flex justify-between"><dt>Memory confidence</dt><dd className="text-ink">{percent(s.confidence)}</dd></div>}
      </dl>
      {backed.length > 0 && (
        <div className="mt-5">
          <h3 className="mb-2 font-semibold">What it supports</h3>
          <ul className="text-soft grid gap-2">{backed.map((c, i) => <li key={i}>{c.text}</li>)}</ul>
        </div>
      )}
      {to && <Link to={to} className="text-accent mt-5 inline-block hover:underline">{s.document_id ? 'Open it in the document' : 'Open the conversation'}</Link>}
    </aside>
  )
}
