import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Download, LogOut } from 'lucide-react'
import { useState, type FormEvent, type ReactNode } from 'react'
import { Button, Failure, Field, Loading, Modal, PageHeader, useToast } from '../components/ui'
import { api } from '../lib/api'
import { useAuth } from '../lib/auth'
import { date } from '../lib/format'
import type { AppSettings, User } from '../lib/types'

function Section({ title, note, children }: { title: string; note?: string; children: ReactNode }) {
  return (
    <section className="border-line grid gap-x-10 gap-y-4 border-t py-8 md:grid-cols-[260px_1fr]">
      <div>
        <h2 className="text-lg font-semibold">{title}</h2>
        {note && <p className="text-soft mt-1">{note}</p>}
      </div>
      <div className="max-w-xl">{children}</div>
    </section>
  )
}

export default function SettingsPage() {
  const { user, setUser, signOut, adopt, clear } = useAuth()
  const [deleting, setDeleting] = useState(false)
  const [busy, setBusy] = useState('')
  const client = useQueryClient()
  const toast = useToast()
  const settings = useQuery({ queryKey: ['settings'], queryFn: () => api.get<AppSettings>('/settings') })
  const run = async (name: string, fn: () => Promise<unknown>) => {
    setBusy(name)
    try {
      await fn()
    } catch (e) {
      toast((e as Error).message, 'error')
    }
    setBusy('')
  }
  const patch = (body: Partial<AppSettings>) =>
    run('settings', async () => {
      client.setQueryData(['settings'], await api.patch<AppSettings>('/settings', body))
      toast('Saved')
    })
  const s = settings.data

  return (
    <>
      <PageHeader title="Settings" actions={<Button icon={LogOut} onClick={signOut}>Sign out</Button>} />
      <Section title="Profile" note={`${user!.email}. Member since ${date(user!.created_at)}`}>
        <form className="flex items-end gap-2" onSubmit={(e: FormEvent<HTMLFormElement>) => {
          e.preventDefault()
          const name = new FormData(e.currentTarget).get('name')
          run('name', async () => { setUser(await api.patch<User>('/auth/me', { name })); toast('Name updated') })
        }}>
          <div className="flex-1"><Field label="Name">{(id) => <input id={id} name="name" className="field" required maxLength={120} defaultValue={user!.name} autoComplete="name" />}</Field></div>
          <Button type="submit" busy={busy === 'name'}>Save name</Button>
        </form>
      </Section>
      <Section title="Assistant" note="How answers are written. Whichever you choose, every sentence is checked against your sources.">
        {settings.isPending ? <Loading rows={2} /> : settings.isError ? <Failure error={settings.error} /> : s && (
          <fieldset disabled={busy === 'settings'} className="grid gap-3">
            <legend className="mb-2 font-medium">Answer writer</legend>
            {s.providers.map((p) => (
              <label key={p.name} className="panel has-checked:border-accent flex cursor-pointer items-start gap-3 px-4 py-3">
                <input type="radio" name="provider" checked={s.llm_provider === p.name} onChange={() => patch({ llm_provider: p.name })} className="accent-accent mt-1 size-4" />
                <span>
                  <span className="block font-medium">{p.label}</span>
                  <span className="text-soft text-sm">{p.external ? 'Your question and the passages found for it are sent to this service.' : 'Runs on this server. Nothing leaves it.'}</span>
                </span>
              </label>
            ))}
            <label className="mt-3 flex cursor-pointer items-start gap-3">
              <input type="checkbox" checked={s.remember_conversations} onChange={(e) => patch({ remember_conversations: e.target.checked })} className="accent-accent mt-1 size-4" />
              <span><span className="block font-medium">Remember what I say</span><span className="text-soft text-sm">Statements about yourself in a conversation are kept as memories. Questions are not.</span></span>
            </label>
          </fieldset>
        )}
      </Section>
      <Section title="Password" note="Changing it signs you out everywhere else.">
        <form className="grid gap-4" onSubmit={(e: FormEvent<HTMLFormElement>) => {
          e.preventDefault()
          const form = e.currentTarget
          const f = new FormData(form)
          run('password', async () => {
            adopt(await api.post('/auth/password', { current_password: f.get('current'), new_password: f.get('next') }))
            form.reset()
            toast('Password changed')
          })
        }}>
          <Field label="Current password">{(id) => <input id={id} name="current" type="password" className="field" required autoComplete="current-password" />}</Field>
          <Field label="New password" hint="At least 10 characters">{(id) => <input id={id} name="next" type="password" className="field" required minLength={10} autoComplete="new-password" />}</Field>
          <div><Button type="submit" busy={busy === 'password'}>Change password</Button></div>
        </form>
      </Section>
      <Section title="Your data" note="Take it with you, or remove it completely.">
        <div className="flex flex-wrap gap-2">
          <Button icon={Download} busy={busy === 'export'} onClick={() => run('export', () => api.download('/settings/export', 'memory-os-export.json'))}>Export everything</Button>
          <Button tone="danger" onClick={() => setDeleting(true)}>Delete account</Button>
        </div>
      </Section>
      {deleting && (
        <Modal title="Delete your account?" onClose={() => setDeleting(false)}>
          <form className="grid gap-4" onSubmit={(e: FormEvent<HTMLFormElement>) => {
            e.preventDefault()
            const password = new FormData(e.currentTarget).get('password')
            run('delete', async () => { await api.del('/auth/me', { password }); clear() })
          }}>
            <p className="text-soft">Every document, memory and conversation is deleted for good. Export first if you want a copy.</p>
            <Field label="Password">{(id) => <input id={id} name="password" type="password" className="field" required autoComplete="current-password" />}</Field>
            <div className="flex justify-end gap-2"><Button onClick={() => setDeleting(false)}>Cancel</Button><Button type="submit" tone="danger" busy={busy === 'delete'}>Delete account</Button></div>
          </form>
        </Modal>
      )}
    </>
  )
}
