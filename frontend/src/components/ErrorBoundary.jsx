import React from 'react'
import ErrorFallback from './ErrorFallback'
import { reportRenderError } from '../monitoring/errorReporter'

/**
 * ErrorBoundary Component
 *
 * A safety net around part of the app. If a component throws an error while
 * it is being drawn, React normally removes the whole app and leaves a
 * blank white screen. This catches the error instead and:
 *   1. reports it to Error Monitoring (with the component and page name),
 *   2. shows a safe message with an error reference ID, "Try again" and
 *      "Go to the Dashboard".
 *
 * App.jsx uses two of them:
 *   - a page boundary around the open page (the sidebar and header keep working)
 *   - an app boundary around everything, as a last resort
 *
 * It has to be a class: React has no hook for catching render errors.
 *
 * @param {Object} props
 * @param {React.ReactNode} props.children - the part to protect
 * @param {() => void} [props.onGoHome] - opens the Dashboard
 * @param {string} [props.name] - which page or area this is, e.g. "Articles page"
 * @param {string} [props.title] - heading of the fallback message
 * @param {string} [props.message] - explanation in the fallback message
 */
export class ErrorBoundary extends React.Component {
  constructor(props) {
    super(props)
    this.state = { error: null, referenceId: null }
  }

  // React calls this when something below threw while rendering
  static getDerivedStateFromError(error) {
    return { error }
  }

  componentDidCatch(error, info) {
    // Keep the details for developers (browser console)
    console.error('A page failed to render:', error, info?.componentStack)
    const referenceId = reportRenderError(error, {
      componentStack: info?.componentStack,
      componentName: this.props.name,
    })
    this.setState({ referenceId })
  }

  handleRetry = () => {
    this.setState({ error: null, referenceId: null })
  }

  render() {
    if (!this.state.error) return this.props.children

    return (
      <ErrorFallback
        title={this.props.title}
        message={this.props.message}
        referenceId={this.state.referenceId}
        error={this.state.error}
        onRetry={this.handleRetry}
        onGoHome={this.props.onGoHome}
      />
    )
  }
}

export default ErrorBoundary
