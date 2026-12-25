import { Component, Suspense } from 'react'
import type { ReactNode } from 'react'
import { CircleAlert, RefreshCw } from 'lucide-react'

type Props = { request: Promise<unknown>; name: string; children: ReactNode; retry: () => void }

class Boundary extends Component<Props, { failed: boolean }> {
  state = { failed: false }

  componentDidUpdate(previous: Props) {
    if (this.state.failed && previous.request !== this.props.request) {
      this.setState({ failed: false })
    }
  }

  static getDerivedStateFromError() {
    return { failed: true }
  }

  render() {
    if (!this.state.failed) return this.props.children
    return <div className="empty-state section-error" role="alert">
      <CircleAlert size={24} />
      <h3>Unable to load {this.props.name}</h3>
      <button className="button secondary" onClick={this.props.retry}>
        <RefreshCw size={16} /> Retry {this.props.name}
      </button>
    </div>
  }
}

export function Section({ name, children, retry, request }: Props) {
  const fallback = name === 'totals'
    ? <div className="metrics" role="status" aria-label="Loading totals">
        {Array.from({ length: 4 }, (_, index) => <div className="metric placeholder" key={index}><span /><span /><span /></div>)}
      </div>
    : <div className="skeleton-rows" role="status" aria-label="Loading payroll records">
        {Array.from({ length: 7 }, (_, index) => <div key={index}><span /><span /><span /></div>)}
      </div>

  return <Boundary request={request} name={name} retry={retry}>
    <Suspense fallback={fallback}>{children}</Suspense>
  </Boundary>
}
