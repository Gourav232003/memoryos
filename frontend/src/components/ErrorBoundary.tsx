import { Component, type ReactNode } from 'react'
import { Button } from './ui'

/** Keeps a fault on one page from blanking the whole application. */
export class ErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false }

  static getDerivedStateFromError() {
    return { failed: true }
  }

  render() {
    if (!this.state.failed) return this.props.children
    return (
      <div role="alert" className="mx-auto max-w-md px-6 py-20 text-center">
        <h1 className="text-xl font-semibold">This page stopped working</h1>
        <p className="text-soft mt-1 mb-5">Nothing you saved is affected.</p>
        <Button tone="solid" onClick={() => window.location.reload()}>
          Reload the page
        </Button>
      </div>
    )
  }
}
