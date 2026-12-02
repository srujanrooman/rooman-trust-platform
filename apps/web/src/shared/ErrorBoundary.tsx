import { Component, type ErrorInfo, type ReactNode } from 'react'

interface Props {
  children: ReactNode
}
interface State {
  failed: boolean
}

/** Catches render errors. Never shows stack traces or technical detail to users. */
export class ErrorBoundary extends Component<Props, State> {
  state: State = { failed: false }

  static getDerivedStateFromError(): State {
    return { failed: true }
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    console.error('ui error', error.message, info.componentStack)
  }

  render(): ReactNode {
    if (this.state.failed) {
      return (
        <div role="alert" className="p-8">
          <h1 className="text-xl font-semibold">Something went wrong</h1>
          <p>Please reload the page. If this continues, contact your administrator.</p>
        </div>
      )
    }
    return this.props.children
  }
}
