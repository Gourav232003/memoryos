import { useState, type FormEvent } from 'react'
import { Mark } from '../components/Shell'
import { Button, Field } from '../components/ui'
import { useAuth } from '../lib/auth'

/** Three real kinds of statement and how the product treats them. */
const STRATA = [
  { text: 'Spaced repetition spreads review sessions over increasing intervals.', note: 'A fact, kept with the page it came from' },
  { text: 'I am preparing for a statistics exam in June.', note: 'Something you said, remembered next time' },
  { text: 'Its capacity is about seven items. Later work put the figure closer to four.', note: 'Two sources that disagree, brought to your attention' },
]

export function AuthPage() {
  const { signIn, register } = useAuth()
  const [mode, setMode] = useState<'in' | 'up'>('in')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    const f = new FormData(e.currentTarget)
    const get = (k: string) => String(f.get(k) ?? '')
    setBusy(true)
    setError('')
    try {
      if (mode === 'in') await signIn(get('email'), get('password'))
      else await register(get('name'), get('email'), get('password'))
    } catch (x) {
      setError((x as Error).message)
      setBusy(false)
    }
  }

  return (
    <div className="grid min-h-full lg:grid-cols-[1.15fr_1fr]">
      <section className="border-line hidden flex-col justify-between overflow-hidden border-r bg-linear-to-br from-[#1b2026] to-[#111214] p-12 lg:flex">
        <div className="flex items-center gap-3">
          <Mark size={34} />
          <span className="text-lg font-semibold">MEMORY OS</span>
        </div>
        <ol className="grid max-w-xl gap-9">
          {STRATA.map((s, i) => (
            <li key={s.note} style={{ marginLeft: i * 28 }}>
              <p className="own text-[27px]! leading-snug!">{s.text}</p>
              <p className="text-faint mt-2">{s.note}</p>
            </li>
          ))}
        </ol>
        <p className="text-soft max-w-md">
          Everything you read, write and ask, connected and kept. Answers come only from what you have saved.
        </p>
      </section>
      <section className="grid place-items-center px-5 py-12">
        <form onSubmit={submit} className="grid w-full max-w-sm gap-5">
          <div className="flex items-center gap-3 lg:hidden">
            <Mark />
            <span className="font-semibold">MEMORY OS</span>
          </div>
          <h1 className="text-3xl font-semibold tracking-tight">
            {mode === 'in' ? 'Sign in' : 'Create your account'}
          </h1>
          {mode === 'up' && (
            <Field label="Name">
              {(id) => <input id={id} name="name" className="field h-11" autoComplete="name" required maxLength={120} />}
            </Field>
          )}
          <Field label="Email">
            {(id) => <input id={id} name="email" type="email" className="field h-11" autoComplete="email" required />}
          </Field>
          <Field label="Password" hint={mode === 'up' ? 'At least 10 characters' : undefined}>
            {(id) => (
              <input
                id={id}
                name="password"
                type="password"
                className="field h-11"
                autoComplete={mode === 'in' ? 'current-password' : 'new-password'}
                minLength={mode === 'up' ? 10 : undefined}
                required
              />
            )}
          </Field>
          {error && (
            <p role="alert" className="text-critical-ink">
              {error}
            </p>
          )}
          <Button type="submit" tone="solid" busy={busy} className="h-11">
            {mode === 'in' ? 'Sign in' : 'Create account'}
          </Button>
          <p className="text-soft">
            {mode === 'in' ? 'New here?' : 'Already have an account?'}{' '}
            <button
              type="button"
              className="text-accent underline-offset-4 hover:underline"
              onClick={() => {
                setMode(mode === 'in' ? 'up' : 'in')
                setError('')
              }}
            >
              {mode === 'in' ? 'Create an account' : 'Sign in'}
            </button>
          </p>
        </form>
      </section>
    </div>
  )
}
