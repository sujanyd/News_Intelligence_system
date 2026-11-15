import React from 'react'

/**
 * ErrorBoundary Component
 *
 * A safety net around the open page. If a component throws an error while
 * it is being drawn, React normally removes the whole app and leaves a
 * blank white screen. This catches the error instead and shows a message
 * with two ways out: draw the page again, or go to the Dashboard.
 *
 * The sidebar and header are outside this boundary, so they keep working.
 *
 * It has to be a class: React has no hook for catching render errors.
 *
 * @param {Object} props
 * @param {React.ReactNode} props.children - the page to protect
 * @param {() => void} [props.onGoHome] - opens the Dashboard
 */
export class ErrorBoundary extends React.Component {
  constructor(props) {
    super(props)
    this.state = { error: null }
  }

  // React calls this when something below threw while rendering
  static getDerivedStateFromError(error) {
    return { error }
  }

  componentDidCatch(error, info) {
    // Keep the details for developers (browser console)
    console.error('A page failed to render:', error, info?.componentStack)
  }

  handleRetry = () => {
    this.setState({ error: null })
  }

  render() {
    if (!this.state.error) return this.props.children

    return (
      <div className="alert-banner warning error-boundary" role="alert">
        <div>
          <strong>This page could not be shown.</strong>
          <p>
            Something went wrong while drawing it. Your data is not affected. You can try again
            or go back to the Dashboard.
          </p>
          <p className="ad-section-note">Details: {String(this.state.error?.message || this.state.error)}</p>
          <div className="hero-actions">
            <button type="button" className="btn btn-primary btn-sm" onClick={this.handleRetry}>
              Try again
            </button>
            {this.props.onGoHome && (
              <button type="button" className="btn btn-secondary btn-sm" onClick={this.props.onGoHome}>
                Go to the Dashboard
              </button>
            )}
          </div>
        </div>
      </div>
    )
  }
}

export default ErrorBoundary
