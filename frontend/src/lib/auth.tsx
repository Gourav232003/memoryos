import { useQueryClient } from '@tanstack/react-query'
import { createContext, use, useCallback, useEffect, useMemo, useState, type ReactNode } from 'react'
import { api, refreshSession, setSignedOutHandler, storeSession } from './api'
import type { User } from './types'

interface Session {
  access_token: string
  user: User
}

interface Auth {
  user: User | null
  ready: boolean
  signIn: (email: string, password: string) => Promise<void>
  register: (name: string, email: string, password: string) => Promise<void>
  signOut: () => Promise<void>
  adopt: (s: Session) => void
  setUser: (u: User) => void
  clear: () => void
}

const Context = createContext<Auth | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null)
  const [ready, setReady] = useState(false)
  const client = useQueryClient()

  const clear = useCallback(() => {
    storeSession(null)
    setUser(null)
    client.clear() // nothing from one account may be shown to the next
  }, [client])

  const adopt = useCallback((s: Session) => {
    storeSession(s)
    setUser(s.user)
  }, [])

  useEffect(() => {
    setSignedOutHandler(clear)
    refreshSession()
      .then((s) => s && setUser(s.user))
      .catch(() => {})
      .finally(() => setReady(true))
  }, [clear])

  const value = useMemo<Auth>(
    () => ({
      user,
      ready,
      adopt,
      setUser,
      clear,
      signIn: async (email, password) => adopt(await api.post('/auth/login', { email, password })),
      register: async (name, email, password) =>
        adopt(await api.post('/auth/register', { name, email, password })),
      signOut: async () => {
        await api.post('/auth/logout').catch(() => {})
        clear()
      },
    }),
    [user, ready, adopt, clear],
  )
  return <Context value={value}>{children}</Context>
}

export function useAuth(): Auth {
  const auth = use(Context)
  if (!auth) throw new Error('useAuth needs AuthProvider')
  return auth
}
