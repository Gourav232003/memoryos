import { useQuery } from '@tanstack/react-query'
import clsx from 'clsx'
import {
  Brain,
  Compass,
  LayoutDashboard,
  Library,
  MessageSquareText,
  Search,
  Settings,
  Waypoints,
  type LucideIcon,
} from 'lucide-react'
import { useEffect, useState } from 'react'
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'
import { api, query } from '../lib/api'
import { useAuth } from '../lib/auth'
import { ErrorBoundary } from './ErrorBoundary'
import type { DashboardData, Doc, EntityHit } from '../lib/types'

const NAV: { to: string; label: string; short: string; icon: LucideIcon }[] = [
  { to: '/', label: 'Dashboard', short: 'Home', icon: LayoutDashboard },
  { to: '/knowledge', label: 'My Knowledge', short: 'Knowledge', icon: Library },
  { to: '/memory', label: 'AI Memory', short: 'Memory', icon: Brain },
  { to: '/graph', label: 'Knowledge Graph', short: 'Graph', icon: Waypoints },
  { to: '/assistant', label: 'AI Assistant', short: 'Ask', icon: MessageSquareText },
  { to: '/discoveries', label: 'Discoveries', short: 'Discover', icon: Compass },
  { to: '/settings', label: 'Settings', short: 'Settings', icon: Settings },
]

export function Mark({ size = 28 }: { size?: number }) {
  return <img src="/favicon.svg" width={size} height={size} alt="" />
}

export function Shell() {
  const [open, setOpen] = useState(false)
  const { user } = useAuth()
  const { pathname } = useLocation()
  const summary = useQuery({
    queryKey: ['dashboard', 30],
    queryFn: () => api.get<DashboardData>('/dashboard?days=30'),
    staleTime: 30_000,
  })
  const alerts = summary.data?.totals.open_contradictions ?? 0

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        setOpen((o) => !o)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  const fullBleed = pathname.startsWith('/graph') || pathname.startsWith('/assistant')
  return (
    <div className="flex h-full">
      <a
        href="#main"
        className="bg-ink text-ground sr-only z-50 rounded-lg px-3 py-2 focus:not-sr-only focus:fixed focus:top-3 focus:left-3"
      >
        Skip to content
      </a>
      <aside className="border-line hidden w-60 shrink-0 flex-col border-r bg-linear-to-b from-[#16181b] to-[#111214] px-3 py-5 md:flex">
        <div className="mb-6 flex items-center gap-2.5 px-2">
          <Mark />
          <span className="font-semibold tracking-tight">MEMORY OS</span>
        </div>
        <button
          type="button"
          onClick={() => setOpen(true)}
          className="border-line text-faint hover:border-line-strong mb-4 flex h-10 items-center gap-2 rounded-lg border px-3 text-left"
        >
          <Search size={16} /> Find or ask
          <kbd className="ml-auto font-sans text-xs">Ctrl K</kbd>
        </button>
        <nav aria-label="Main" className="grid gap-0.5">
          {NAV.map(({ to, label, icon: Icon }) => (
            <NavLink
              key={to}
              to={to}
              end={to === '/'}
              className={({ isActive }) =>
                clsx(
                  'flex h-10 items-center gap-3 rounded-lg px-3 font-medium transition-colors',
                  isActive ? 'bg-raised text-ink' : 'text-soft hover:text-ink',
                )
              }
            >
              <Icon size={18} strokeWidth={1.75} />
              {label}
              {to === '/discoveries' && alerts > 0 && (
                <span
                  className="bg-warning ml-auto size-2 rounded-full"
                  title={`${alerts} open contradictions`}
                  role="img"
                  aria-label={`${alerts} open contradictions`}
                />
              )}
            </NavLink>
          ))}
        </nav>
        <p className="text-faint mt-auto truncate px-3 text-sm">{user?.name}</p>
      </aside>

      <main id="main" className="flex min-w-0 flex-1 flex-col overflow-y-auto pb-16 md:pb-0">
        <ErrorBoundary key={pathname.split('/')[1]}>
        {fullBleed ? (
          <Outlet />
        ) : (
          <div className="mx-auto w-full max-w-6xl px-4 py-6 sm:px-8 sm:py-9">
            <Outlet />
          </div>
        )}
        </ErrorBoundary>
      </main>

      <nav
        aria-label="Main"
        className="glass fixed inset-x-0 bottom-0 z-30 flex justify-between overflow-x-auto border-x-0! border-b-0! px-1 md:hidden"
      >
        {NAV.map(({ to, label, short, icon: Icon }) => (
          <NavLink
            key={to}
            to={to}
            end={to === '/'}
            aria-label={label}
            className={({ isActive }) =>
              clsx(
                'grid h-15 min-w-[50px] flex-1 content-center justify-items-center gap-0.5 text-[11px]',
                isActive ? 'text-ink' : 'text-faint',
              )
            }
          >
            <Icon size={19} strokeWidth={1.75} />
            {short}
          </NavLink>
        ))}
      </nav>
      {open && <Palette onClose={() => setOpen(false)} />}
    </div>
  )
}

interface Command {
  key: string
  label: string
  detail: string
  icon: LucideIcon
  to: string
}

function Palette({ onClose }: { onClose: () => void }) {
  const [text, setText] = useState('')
  const [term, setTerm] = useState('')
  const [index, setIndex] = useState(0)
  const navigate = useNavigate()

  useEffect(() => {
    const t = setTimeout(() => setTerm(text.trim()), 150)
    return () => clearTimeout(t)
  }, [text])

  const found = useQuery({
    queryKey: ['palette', term],
    enabled: term.length > 0,
    queryFn: async () => {
      const [docs, entities] = await Promise.all([
        api.get<{ items: Doc[] }>('/documents' + query({ q: term, limit: 5 })),
        api.get<EntityHit[]>('/graph/entities' + query({ q: term })),
      ])
      return { docs: docs.items, entities: entities.slice(0, 5) }
    },
  })

  const q = encodeURIComponent(text.trim())
  const commands: Command[] = text.trim()
    ? [
        { key: 'ask', label: `Ask "${text.trim()}"`, detail: 'Assistant', icon: MessageSquareText, to: `/assistant?q=${q}` },
        { key: 'search', label: `Search for "${text.trim()}"`, detail: 'Passages', icon: Search, to: `/knowledge?search=${q}` },
        ...(found.data?.docs ?? []).map((d) => ({
          key: d.id, label: d.title, detail: 'Document', icon: Library, to: `/knowledge/${d.id}`,
        })),
        ...(found.data?.entities ?? []).map((e) => ({
          key: e.id, label: e.name, detail: e.type[0].toUpperCase() + e.type.slice(1), icon: Waypoints, to: `/graph?focus=${e.id}`,
        })),
      ]
    : NAV.map((n) => ({ key: n.to, label: n.label, detail: 'Go to', icon: n.icon, to: n.to }))
  const active = Math.min(index, commands.length - 1)

  const go = (c: Command) => {
    onClose()
    navigate(c.to)
  }

  return (
    <div className="fixed inset-0 z-40 bg-black/50 px-4 pt-[14vh]" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div role="dialog" aria-modal="true" aria-label="Find or ask" className="glass mx-auto max-w-xl overflow-hidden rounded-2xl shadow-2xl shadow-black/60">
        <input
          autoFocus
          role="combobox"
          aria-expanded="true"
          aria-controls="palette-list"
          aria-activedescendant={`palette-${active}`}
          aria-label="Find or ask"
          value={text}
          onChange={(e) => {
            setText(e.target.value)
            setIndex(0)
          }}
          onKeyDown={(e) => {
            if (e.key === 'Escape') onClose()
            else if (e.key === 'ArrowDown') setIndex((active + 1) % commands.length)
            else if (e.key === 'ArrowUp') setIndex((active - 1 + commands.length) % commands.length)
            else if (e.key === 'Enter') go(commands[active])
            else return
            e.preventDefault()
          }}
          placeholder="Find a document or concept, or ask a question"
          className="placeholder:text-faint h-14 w-full bg-transparent px-5 text-lg outline-none"
        />
        <ul id="palette-list" role="listbox" className="border-line max-h-80 overflow-y-auto border-t p-2">
          {commands.map((c, i) => (
            <li
              key={c.key}
              id={`palette-${i}`}
              role="option"
              aria-selected={i === active}
              onMouseEnter={() => setIndex(i)}
              onMouseDown={(e) => {
                e.preventDefault()
                go(c)
              }}
              className={clsx('flex h-11 cursor-pointer items-center gap-3 rounded-lg px-3', i === active && 'bg-raised')}
            >
              <c.icon size={16} className="text-faint shrink-0" />
              <span className="truncate">{c.label}</span>
              <span className="text-faint ml-auto shrink-0 text-sm">{c.detail}</span>
            </li>
          ))}
        </ul>
      </div>
    </div>
  )
}
