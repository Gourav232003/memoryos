import { keepPreviousData, useQuery, useQueryClient } from '@tanstack/react-query'
import { Background, BaseEdge, Controls, EdgeLabelRenderer, Handle, Position, ReactFlow, ReactFlowProvider, getStraightPath, useReactFlow, type Edge, type EdgeProps, type Node, type NodeProps } from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import clsx from 'clsx'
import { Crosshair, List, Route, Search, Trash2, Waypoints, X } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { Button, Confidence, Confirm, Empty, Failure, IconButton, Loading, Tag, useToast } from '../components/ui'
import { api, query } from '../lib/api'
import { date, plural, relation } from '../lib/format'
import { layout, radius } from '../lib/layout'
import type { EntityDetail, EntityHit, EntityType, Graph, GraphNode } from '../lib/types'

const TYPES: { type: EntityType; label: string; colour: string }[] = [
  { type: 'concept', label: 'Concepts', colour: '#338ced' },
  { type: 'person', label: 'People', colour: '#e76624' },
  { type: 'organisation', label: 'Organisations', colour: '#00a888' },
  { type: 'place', label: 'Places', colour: '#d28e05' },
  { type: 'event', label: 'Events', colour: '#e24d8b' },
  { type: 'work', label: 'Works', colour: '#9887ef' },
  { type: 'document', label: 'Documents', colour: '#b4b4b0' },
]
const colourOf = Object.fromEntries(TYPES.map((t) => [t.type, t.colour])) as Record<EntityType, string>

// A small screen shows fewer nodes, at a size that can be read and tapped.
const narrow = window.matchMedia('(max-width: 767px)').matches

type EntityNode = Node<{ node: GraphNode; dim: boolean; focus: boolean }, 'entity'>
type RelationEdge = Edge<{ label: string; show: boolean; plain: boolean; dim: boolean }, 'relation'>

function EntityView({ data }: NodeProps<EntityNode>) {
  const { node: n, dim, focus } = data
  const size = radius(n.mentions) * 2
  return (
    <div className={clsx('relative transition-opacity', dim && 'opacity-20')} style={{ width: size, height: size }}>
      <Handle type="target" position={Position.Top} className="invisible top-1/2! left-1/2!" isConnectable={false} />
      <Handle type="source" position={Position.Top} className="invisible top-1/2! left-1/2!" isConnectable={false} />
      <div
        className={clsx('size-full', n.type === 'document' ? 'rounded-[5px]' : 'rounded-full')}
        style={{ background: colourOf[n.type], boxShadow: focus ? '0 0 0 3px #111214, 0 0 0 5px #f1f0ed' : '0 0 0 2px #111214' }}
      />
      <span className="absolute top-full left-1/2 mt-1 max-w-40 -translate-x-1/2 truncate text-[13px] whitespace-nowrap [text-shadow:0_0_4px_#111214,0_0_4px_#111214]">
        {n.name}
      </span>
    </div>
  )
}

function RelationView({ sourceX, sourceY, targetX, targetY, data }: EdgeProps<RelationEdge>) {
  const [path, x, y] = getStraightPath({ sourceX, sourceY, targetX, targetY })
  return (
    <>
      <BaseEdge path={path} style={{ stroke: data?.show ? '#9fd0ff' : '#4a4e54', strokeWidth: data?.show ? 1.75 : 1, opacity: data?.dim ? 0.15 : 1 }} />
      {data?.show && !data.plain && (
        <EdgeLabelRenderer>
          <span className="bg-ground text-soft pointer-events-none absolute rounded px-1 text-xs" style={{ transform: `translate(-50%,-50%) translate(${x}px,${y}px)` }}>{data.label}</span>
        </EdgeLabelRenderer>
      )}
    </>
  )
}

const nodeTypes = { entity: EntityView }
const edgeTypes = { relation: RelationView }

export default function GraphPage() {
  return (
    <ReactFlowProvider>
      <Explorer />
    </ReactFlowProvider>
  )
}

function Explorer() {
  const [params, setParams] = useSearchParams()
  const focus = params.get('focus')
  const [hidden, setHidden] = useState<Set<EntityType>>(new Set())
  const [asList, setAsList] = useState(false)
  const [path, setPath] = useState<{ start: string; name: string; end?: string } | null>(null)
  const flow = useReactFlow()
  const shown = TYPES.filter((t) => t.type !== 'document' && !hidden.has(t.type)).map((t) => t.type)

  const graph = useQuery({
    queryKey: ['graph', focus, shown.join(), hidden.has('document'), path?.start, path?.end],
    queryFn: () =>
      path?.end
        ? api.get<Pick<Graph, 'nodes' | 'edges'>>('/graph/path' + query({ start: path.start, end: path.end })).then((g): Graph => ({ total_entities: 0, total_relations: 0, ...g }))
        : api.get<Graph>('/graph' + query({ centre: focus, depth: focus ? 2 : undefined, types: shown, include_documents: !hidden.has('document') ? 'true' : undefined, limit: narrow ? 24 : focus ? 40 : 60 })),
    placeholderData: keepPreviousData,
    enabled: shown.length > 0,
  })
  const g = graph.data
  const places = useMemo(() => (g ? layout(g) : new Map<string, { x: number; y: number }>()), [g])

  useEffect(() => {
    const t = setTimeout(() => flow.fitView({ padding: narrow ? { top: '104px', bottom: '56px', left: '30px', right: '30px' } : { top: '84px', bottom: '84px', left: '70px', right: '70px' }, minZoom: 0.35, duration: 400, maxZoom: 1.3 }), 60)
    return () => clearTimeout(t)
  }, [places, flow, asList])

  const near = useMemo(() => {
    if (!g || !focus || path?.end) return null
    const s = new Set([focus])
    for (const e of g.edges) {
      if (e.source === focus) s.add(e.target)
      if (e.target === focus) s.add(e.source)
    }
    return s
  }, [g, focus, path])

  const nodes: EntityNode[] = (g?.nodes ?? []).map((n) => {
    const p = places.get(n.id) ?? { x: 0, y: 0 }
    const r = radius(n.mentions)
    return {
      id: n.id,
      type: 'entity',
      position: { x: p.x - r, y: p.y - r },
      data: { node: n, focus: n.id === focus, dim: Boolean(near && !near.has(n.id)) },
      ariaLabel: `${n.name}, ${n.type}`,
    }
  })
  const edges: RelationEdge[] = (g?.edges ?? []).map((e) => {
    const touching = e.source === focus || e.target === focus
    return { id: e.id, source: e.source, target: e.target, type: 'relation', focusable: false, data: { label: relation(e.type), plain: e.type === 'mentions' || (e.type === 'related_to' && !path?.end), show: Boolean(path?.end) || touching, dim: Boolean(near && !touching) } }
  })

  const select = (n: { id: string; type: EntityType; name: string }) => {
    if (path && !path.end && n.type !== 'document') {
      if (n.id !== path.start) setPath({ ...path, end: n.id })
      return
    }
    if (n.type !== 'document') setParams({ focus: n.id }, { replace: true })
    else window.open(`/knowledge/${n.id}`, '_self')
  }
  const reset = () => {
    setPath(null)
    setParams({}, { replace: true })
  }

  if (graph.isPending && shown.length) return <div className="p-8"><Loading /></div>
  if (graph.isError) return <div className="p-8"><Failure error={graph.error} retry={graph.refetch} /></div>
  if (g && !g.nodes.length && !focus && !path && hidden.size === 0) {
    return <div className="mx-auto w-full max-w-3xl p-8"><Empty icon={Waypoints} title="No graph yet" action={<Link to="/knowledge" className="text-accent hover:underline">Add documents</Link>}>Concepts and the links between them are drawn from what you save.</Empty></div>
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col lg:flex-row">
      <div className="relative min-h-0 min-w-0 flex-1">
        <div className="absolute inset-x-3 top-3 z-10 flex flex-wrap items-start gap-2 sm:inset-x-5 sm:top-5">
          <h1 className="sr-only">Knowledge Graph</h1>
          <EntitySearch onPick={select} placeholder={path && !path.end ? `Link ${path.name} to…` : 'Find a concept or name'} />
          <Button icon={asList ? Waypoints : List} onClick={() => setAsList(!asList)}>{asList ? 'Show graph' : 'Show list'}</Button>
          {(focus || path) && <Button icon={X} onClick={reset}>Show everything</Button>}
        </div>
        {path && (
          <p role="status" className="glass absolute top-28 left-3 z-10 max-w-sm rounded-xl px-4 py-2.5 sm:top-18 sm:left-5">
            {!path.end ? `Choose something to connect with ${path.name}.` : g?.nodes.length ? `The shortest route from ${path.name}, ${plural(g.edges.length, 'step')}.` : `Nothing in your sources links ${path.name} to that yet.`}
          </p>
        )}
        {asList ? (
          <div className="h-full overflow-y-auto px-5 pt-32 pb-28 sm:pt-20">
            <ul className="panel divide-line divide-y">
              {g?.nodes.map((n) => (
                <li key={n.id}>
                  <button type="button" onClick={() => select(n)} className="hover:bg-raised flex w-full items-center gap-3 px-4 py-2.5 text-left">
                    <span className="size-2.5 rounded-full" style={{ background: colourOf[n.type] }} />
                    <span className="flex-1 truncate">{n.name}</span>
                    <span className="text-faint text-sm">{n.type}, {plural(n.degree, 'link')}</span>
                  </button>
                </li>
              ))}
            </ul>
          </div>
        ) : (
          <ReactFlow
            nodes={nodes}
            edges={edges}
            nodeTypes={nodeTypes}
            edgeTypes={edgeTypes}
            onNodeClick={(_, n) => select(n.data.node)}
            nodesConnectable={false}
            nodesDraggable={false}
            minZoom={0.15}
            maxZoom={2.5}
            style={{ background: 'transparent' }}
          >
            <Background color="#24262a" gap={28} size={1.5} />
            <Controls showInteractive={false} position="bottom-right" />
          </ReactFlow>
        )}
        <div className="absolute bottom-3 left-3 z-10 flex max-w-[calc(100%-70px)] gap-1.5 overflow-x-auto sm:bottom-5 md:flex-wrap sm:left-5" role="group" aria-label="Kinds shown">
          {TYPES.map((t) => {
            const on = !hidden.has(t.type)
            return (
              <button
                key={t.type}
                type="button"
                aria-pressed={on}
                onClick={() => setHidden((h) => {
                  const next = new Set(h)
                  if (on) next.add(t.type)
                  else next.delete(t.type)
                  return next
                })}
                className={clsx('bg-panel border-line flex h-8 shrink-0 items-center gap-1.5 rounded-lg border px-2.5 text-[13px]', !on && 'text-faint line-through')}
              >
                <span className={clsx('size-2.5', t.type === 'document' ? 'rounded-[3px]' : 'rounded-full')} style={{ background: on ? t.colour : '#4a4e54' }} />
                {t.label}
              </button>
            )
          })}
        </div>
      </div>
      {focus && !path && <Details key={focus} id={focus} onClose={reset} onSelect={(id) => setParams({ focus: id }, { replace: true })} onPath={(name) => setPath({ start: focus, name })} />}
    </div>
  )
}

function EntitySearch({ onPick, placeholder }: { onPick: (e: EntityHit) => void; placeholder: string }) {
  const [q, setQ] = useState('')
  const client = useQueryClient()
  const options = (text: string) => ({
    queryKey: ['entities', text],
    queryFn: () => api.get<EntityHit[]>('/graph/entities' + query({ q: text })),
  })
  const found = useQuery({ ...options(q.trim()), enabled: q.trim().length > 0, placeholderData: keepPreviousData })
  const pick = (e: EntityHit) => {
    onPick(e)
    setQ('')
  }
  return (
    <div className="relative w-full max-w-72">
      <Search size={16} className="text-faint absolute top-3 left-3" />
      <input
        aria-label={placeholder}
        value={q}
        onChange={(e) => setQ(e.target.value)}
        onKeyDown={(e) => {
          // Fetch rather than read the list: it may still show results for an earlier letter.
          if (e.key === 'Enter' && q.trim()) client.fetchQuery(options(q.trim())).then((r) => r[0] && pick(r[0]), () => {})
          if (e.key === 'Escape') setQ('')
        }}
        placeholder={placeholder}
        className="field bg-panel! pl-9!"
      />
      {q.trim() && found.data && (
        <ul className="glass absolute mt-1 w-full overflow-hidden rounded-lg p-1">
          {found.data.slice(0, 8).map((e) => (
            <li key={e.id}><button type="button" onClick={() => pick(e)} className="hover:bg-raised flex w-full items-center gap-2 rounded-md px-2.5 py-2 text-left"><span className="size-2 rounded-full" style={{ background: colourOf[e.type] }} /><span className="truncate">{e.name}</span></button></li>
          ))}
          {!found.data.length && <li className="text-soft px-2.5 py-2">No match</li>}
        </ul>
      )}
    </div>
  )
}

function Details({ id, onClose, onSelect, onPath }: { id: string; onClose: () => void; onSelect: (id: string) => void; onPath: (name: string) => void }) {
  const [confirm, setConfirm] = useState(false)
  const client = useQueryClient()
  const toast = useToast()
  const q = useQuery({ queryKey: ['entity', id], queryFn: () => api.get<EntityDetail>(`/graph/entities/${id}`) })
  const e = q.data
  return (
    <aside aria-label="Details" className="border-line bg-panel h-[46%] shrink-0 overflow-y-auto border-t p-5 lg:h-auto lg:w-96 lg:border-t-0 lg:border-l">
      {q.isPending ? <Loading rows={3} /> : q.isError ? <Failure error={q.error} /> : e && (
        <>
          <div className="flex items-start justify-between gap-2">
            <div>
              <h2 className="text-2xl leading-tight font-semibold tracking-tight">{e.name}</h2>
              <p className="text-faint mt-1 flex items-center gap-1.5 text-sm"><span className="size-2 rounded-full" style={{ background: colourOf[e.type] }} />{e.type[0].toUpperCase() + e.type.slice(1)}, first seen {date(e.first_seen)}</p>
            </div>
            <IconButton icon={X} label="Close details" onClick={onClose} />
          </div>
          <div className="mt-4 flex flex-wrap gap-2">
            <Link to={`/assistant?q=${encodeURIComponent(`What do I know about ${e.name}?`)}`} className="bg-ink text-ground inline-flex h-10 items-center rounded-lg px-3.5 font-medium">Ask about it</Link>
            <Button icon={Route} onClick={() => onPath(e.name)}>Find a route</Button>
            <IconButton icon={Trash2} label="Remove from graph" onClick={() => setConfirm(true)} className="mt-0.5" />
          </div>
          {e.relations.length > 0 && (
            <section className="mt-7">
              <h3 className="mb-3 font-semibold">How it connects</h3>
              <ul className="grid gap-4">
                {e.relations.slice(0, 15).map((r) => {
                  const other = r.source.id === id ? r.target : r.source
                  const self = <span className="text-soft">{e.name}</span>
                  const link = <button type="button" onClick={() => onSelect(other.id)} className="text-accent text-left hover:underline">{other.name}</button>
                  return (
                    <li key={r.id}>
                      <p>{r.source.id === id ? self : link} {relation(r.type)} {r.source.id === id ? link : self}</p>
                      {r.evidence[0] && (
                        <p className="own text-soft mt-0.5 line-clamp-3 text-[1em]!">
                          {r.evidence[0].excerpt} <Link to={`/knowledge/${r.evidence[0].document_id}`} className="text-faint font-sans text-[13px] hover:underline">{r.evidence[0].title}</Link>
                        </p>
                      )}
                    </li>
                  )
                })}
              </ul>
            </section>
          )}
          {e.memories.length > 0 && (
            <section className="mt-7">
              <h3 className="mb-3 font-semibold">What you know</h3>
              <ul className="grid gap-3">{e.memories.slice(0, 8).map((m) => <li key={m.id}><p className="own text-[1.05em]!">{m.content}</p><Confidence value={m.confidence} /></li>)}</ul>
            </section>
          )}
          {e.documents.length > 0 && (
            <section className="mt-7">
              <h3 className="mb-3 font-semibold">Where it appears</h3>
              <div className="flex flex-wrap gap-1.5">{e.documents.map((d) => <Link key={d.id} to={`/knowledge/${d.id}`} className="max-w-full"><Tag>{d.title}</Tag></Link>)}</div>
            </section>
          )}
          <p className="text-faint mt-6 flex items-center gap-1.5 text-sm"><Crosshair size={14} /> {plural(e.mentions, 'mention')} in your sources</p>
          {confirm && (
            <Confirm title={`Remove ${e.name}?`} body="It disappears from the graph along with its links. Documents and memories stay as they are, and it can return if you add a document that mentions it." action="Remove" onClose={() => setConfirm(false)}
              onConfirm={async () => {
                await api.del(`/graph/entities/${id}`)
                toast('Removed from the graph')
                onClose()
                await client.invalidateQueries()
              }}
            />
          )}
        </>
      )}
    </aside>
  )
}
