import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { lazy, Suspense } from 'react'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { Shell } from './components/Shell'
import { Loading, ToastProvider } from './components/ui'
import { ApiError } from './lib/api'
import { AuthProvider, useAuth } from './lib/auth'
import { AuthPage } from './pages/Auth'

const Dashboard = lazy(() => import('./pages/Dashboard'))
const Knowledge = lazy(() => import('./pages/Knowledge'))
const DocumentPage = lazy(() => import('./pages/Document'))
const MemoryPage = lazy(() => import('./pages/Memory'))
const GraphPage = lazy(() => import('./pages/Graph'))
const Assistant = lazy(() => import('./pages/Assistant'))
const Discoveries = lazy(() => import('./pages/Discoveries'))
const SettingsPage = lazy(() => import('./pages/Settings'))

const client = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 10_000,
      retry: (count, e) => count < 2 && !(e instanceof ApiError && e.status >= 400 && e.status < 500),
    },
  },
})

function Gate() {
  const { user, ready } = useAuth()
  if (!ready) {
    return (
      <div className="mx-auto max-w-3xl p-8">
        <Loading />
      </div>
    )
  }
  if (!user) return <AuthPage />
  return (
    <Suspense fallback={<div className="p-8"><Loading /></div>}>
      <Routes>
        <Route element={<Shell />}>
          <Route index element={<Dashboard />} />
          <Route path="knowledge" element={<Knowledge />} />
          <Route path="knowledge/:id" element={<DocumentPage />} />
          <Route path="memory" element={<MemoryPage />} />
          <Route path="graph" element={<GraphPage />} />
          <Route path="assistant/:id?" element={<Assistant />} />
          <Route path="discoveries" element={<Discoveries />} />
          <Route path="settings" element={<SettingsPage />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </Suspense>
  )
}

export function App() {
  return (
    <QueryClientProvider client={client}>
      <ToastProvider>
        <AuthProvider>
          <BrowserRouter>
            <Gate />
          </BrowserRouter>
        </AuthProvider>
      </ToastProvider>
    </QueryClientProvider>
  )
}
