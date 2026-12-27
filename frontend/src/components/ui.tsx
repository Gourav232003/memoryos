import clsx from 'clsx'
import { Loader2, X, type LucideIcon } from 'lucide-react'
import {
  createContext,
  use,
  useCallback,
  useEffect,
  useId,
  useRef,
  useState,
  type ButtonHTMLAttributes,
  type ReactNode,
} from 'react'
import { confidenceLabel, percent } from '../lib/format'

export function Button({
  tone = 'quiet',
  icon: Icon,
  busy,
  className,
  children,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  tone?: 'solid' | 'quiet' | 'bare' | 'danger'
  icon?: LucideIcon
  busy?: boolean
}) {
  return (
    <button
      type="button"
      {...rest}
      disabled={rest.disabled || busy}
      className={clsx(
        'inline-flex h-10 shrink-0 items-center justify-center gap-2 rounded-lg px-3.5 font-medium whitespace-nowrap transition-colors disabled:opacity-50',
        tone === 'solid' && 'bg-ink text-ground hover:bg-white',
        tone === 'quiet' && 'bg-raised border-line hover:border-line-strong border',
        tone === 'bare' && 'text-soft hover:bg-raised hover:text-ink',
        tone === 'danger' && 'border-critical/60 text-critical-ink hover:bg-critical/15 border',
        className,
      )}
    >
      {busy ? <Loader2 size={16} className="animate-spin" /> : Icon && <Icon size={16} />}
      {children}
    </button>
  )
}

export function IconButton({
  icon: Icon,
  label,
  className,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { icon: LucideIcon; label: string }) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      {...rest}
      className={clsx(
        'text-faint hover:text-ink hover:bg-raised grid size-9 shrink-0 place-items-center rounded-lg transition-colors disabled:opacity-40',
        className,
      )}
    >
      <Icon size={17} />
    </button>
  )
}

export function PageHeader({
  title,
  children,
  actions,
}: {
  title: string
  children?: ReactNode
  actions?: ReactNode
}) {
  return (
    <header className="mb-6 flex flex-wrap items-end justify-between gap-x-6 gap-y-4">
      <div className="min-w-0">
        <h1 className="text-[28px] leading-tight font-semibold tracking-tight">{title}</h1>
        {children && <p className="text-soft mt-1 max-w-2xl">{children}</p>}
      </div>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </header>
  )
}

export function Tabs<T extends string>({
  value,
  onChange,
  items,
  label,
}: {
  value: T
  onChange: (v: T) => void
  items: { value: T; label: string; count?: number }[]
  label: string
}) {
  return (
    <div role="tablist" aria-label={label} className="border-line mb-6 flex gap-1 overflow-x-auto border-b">
      {items.map((t) => (
        <button
          key={t.value}
          type="button"
          role="tab"
          aria-selected={value === t.value}
          onClick={() => onChange(t.value)}
          className={clsx(
            '-mb-px h-11 border-b-2 px-3 font-medium whitespace-nowrap transition-colors',
            value === t.value ? 'border-accent text-ink' : 'text-faint hover:text-soft border-transparent',
          )}
        >
          {t.label}
          {t.count ? <span className="text-faint ml-1.5 tabular-nums">{t.count}</span> : null}
        </button>
      ))}
    </div>
  )
}

export function Segmented<T extends string>({
  value,
  onChange,
  items,
  label,
}: {
  value: T
  onChange: (v: T) => void
  items: { value: T; label: string }[]
  label: string
}) {
  return (
    <div role="radiogroup" aria-label={label} className="bg-ground border-line flex rounded-lg border p-0.5">
      {items.map((i) => (
        <button
          key={i.value}
          type="button"
          role="radio"
          aria-checked={value === i.value}
          onClick={() => onChange(i.value)}
          className={clsx(
            'h-8 rounded-md px-3 text-sm whitespace-nowrap transition-colors',
            value === i.value ? 'bg-raised text-ink' : 'text-faint hover:text-soft',
          )}
        >
          {i.label}
        </button>
      ))}
    </div>
  )
}

export function Select({
  label,
  value,
  onChange,
  options,
}: {
  label: string
  value: string
  onChange: (v: string) => void
  options: [string, string][]
}) {
  return (
    <select aria-label={label} value={value} onChange={(e) => onChange(e.target.value)} className="field w-auto! max-w-full">
      {options.map(([v, text]) => (
        <option key={v} value={v} className="bg-raised">
          {text}
        </option>
      ))}
    </select>
  )
}

export function Field({ label, hint, children }: { label: string; hint?: string; children: (id: string) => ReactNode }) {
  const id = useId()
  return (
    <div>
      <label htmlFor={id} className="mb-1.5 block font-medium">
        {label}
      </label>
      {children(id)}
      {hint && <p className="text-faint mt-1.5 text-sm">{hint}</p>}
    </div>
  )
}

export function Tag({ children, onClick }: { children: ReactNode; onClick?: () => void }) {
  const style = 'bg-raised text-soft inline-flex h-6 max-w-full items-center truncate rounded-md px-2 text-[13px]'
  return onClick ? (
    <button type="button" onClick={onClick} className={clsx(style, 'hover:text-ink')}>
      {children}
    </button>
  ) : (
    <span className={style}>{children}</span>
  )
}

/** Memory confidence: a bar plus words, so it never relies on colour alone. */
export function Confidence({ value, compact }: { value: number; compact?: boolean }) {
  return (
    <span
      className="inline-flex items-center gap-2 text-[13px]"
      title={`Confidence ${percent(value)}: how strongly your sources support this`}
    >
      <span className="bg-line-strong h-1 w-12 overflow-hidden rounded-full" aria-hidden>
        <span
          className={clsx('block h-full rounded-full', value >= 0.6 ? 'bg-accent' : 'bg-warning')}
          style={{ width: percent(value) }}
        />
      </span>
      <span className="text-soft">{compact ? percent(value) : `${confidenceLabel(value)}, ${percent(value)}`}</span>
    </span>
  )
}

export function Empty({
  icon: Icon,
  title,
  children,
  action,
}: {
  icon: LucideIcon
  title: string
  children?: ReactNode
  action?: ReactNode
}) {
  return (
    <div className="border-line grid justify-items-center rounded-2xl border border-dashed px-6 py-14 text-center">
      <Icon size={26} className="text-faint" strokeWidth={1.5} />
      <h2 className="mt-4 text-lg font-semibold">{title}</h2>
      {children && <p className="text-soft mt-1 max-w-md">{children}</p>}
      {action && <div className="mt-5">{action}</div>}
    </div>
  )
}

export function Loading({ rows = 4 }: { rows?: number }) {
  return (
    <div role="status" aria-label="Loading" className="grid gap-3">
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="bg-panel h-20 animate-pulse rounded-2xl" style={{ opacity: 1 - i * 0.18 }} />
      ))}
    </div>
  )
}

export function Failure({ error, retry }: { error: Error; retry?: () => void }) {
  return (
    <div role="alert" className="panel flex flex-wrap items-center justify-between gap-3 px-5 py-4">
      <p>{error.message}</p>
      {retry && <Button onClick={retry}>Try again</Button>}
    </div>
  )
}

export function Modal({
  title,
  onClose,
  children,
  wide,
}: {
  title: string
  onClose: () => void
  children: ReactNode
  wide?: boolean
}) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const d = ref.current!
    if (!d.open) d.showModal()
  }, [])
  return (
    <dialog
      ref={ref}
      aria-label={title}
      onClose={onClose}
      onMouseDown={(e) => e.target === ref.current && onClose()}
      className={clsx(
        'bg-panel border-line-strong text-ink m-auto max-h-[85dvh] w-[calc(100%-32px)] rounded-2xl border p-0',
        wide ? 'max-w-2xl' : 'max-w-md',
      )}
    >
      <div className="p-5 sm:p-6">
        <div className="mb-4 flex items-start justify-between gap-4">
          <h2 className="text-xl font-semibold">{title}</h2>
          <IconButton icon={X} label="Close" onClick={onClose} className="-mt-1 -mr-1" />
        </div>
        {children}
      </div>
    </dialog>
  )
}

export function Confirm({
  title,
  body,
  action,
  onConfirm,
  onClose,
}: {
  title: string
  body: string
  action: string
  onConfirm: () => Promise<unknown>
  onClose: () => void
}) {
  const [busy, setBusy] = useState(false)
  const toast = useToast()
  return (
    <Modal title={title} onClose={onClose}>
      <p className="text-soft">{body}</p>
      <div className="mt-6 flex justify-end gap-2">
        <Button onClick={onClose}>Cancel</Button>
        <Button
          tone="danger"
          busy={busy}
          onClick={async () => {
            setBusy(true)
            try {
              await onConfirm()
              onClose()
            } catch (e) {
              toast((e as Error).message, 'error')
              setBusy(false)
            }
          }}
        >
          {action}
        </Button>
      </div>
    </Modal>
  )
}

type Toast = { id: number; text: string; tone: 'info' | 'error' }
const ToastContext = createContext<(text: string, tone?: Toast['tone']) => void>(() => {})
export const useToast = () => use(ToastContext)

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Toast[]>([])
  const next = useRef(0)
  const push = useCallback((text: string, tone: Toast['tone'] = 'info') => {
    const id = next.current++
    setItems((t) => [...t.slice(-3), { id, text, tone }])
    setTimeout(() => setItems((t) => t.filter((x) => x.id !== id)), tone === 'error' ? 7000 : 4000)
  }, [])
  return (
    <ToastContext value={push}>
      {children}
      <div
        aria-live="polite"
        className="pointer-events-none fixed inset-x-4 bottom-20 z-50 grid justify-items-center gap-2 md:bottom-6"
      >
        {items.map((t) => (
          <div
            key={t.id}
            role={t.tone === 'error' ? 'alert' : 'status'}
            className={clsx(
              'glass pointer-events-auto max-w-md rounded-xl px-4 py-2.5 shadow-xl shadow-black/40',
              t.tone === 'error' && 'border-critical!',
            )}
          >
            {t.text}
          </div>
        ))}
      </div>
    </ToastContext>
  )
}
