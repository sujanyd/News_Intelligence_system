import React from 'react'
import CopyButton from './CopyButton'
import { sanitizeText } from '../monitoring/errorReporter'

/**
 * ErrorFallback Component
 *
 * The safe message shown instead of a page that crashed. It tells the user,
 * in plain words, what happened and what they can do:
 *   - an error reference ID they can copy and send to an admin
 *   - "Try again" (draw the page again), when that makes sense
 *   - "Go to the Dashboard"
 *
 * It never shows a stack trace. The short technical line is cleaned of
 * secrets and personal data first.
 *
 * @param {Object} props
 * @param {string} [props.title='This page could not be shown.']
 * @param {string} [props.message] - Plain-language explanation
 * @param {string} [props.referenceId] - ID to quote to an admin
 * @param {unknown} [props.error] - The error (only its short message is shown)
 * @param {() => void} [props.onRetry] - Shows "Try again" when given
 * @param {() => void} [props.onGoHome] - Shows "Go to the Dashboard" when given
 */
export function ErrorFallback({
  title = 'This page could not be shown.',
  message = 'Something went wrong while drawing it. Your data is not affected. You can try again or go back to the Dashboard.',
  referenceId,
  error,
  onRetry,
  onGoHome,
}) {
  const shortDetail = error ? sanitizeText(error?.message || error).slice(0, 200) : ''

  return (
    <div className="alert-banner warning error-boundary" role="alert">
      <div>
        <strong>{title}</strong>
        <p>{message}</p>
        {referenceId && (
          <p className="error-reference">
            Error reference: <code>{referenceId}</code>{' '}
            <CopyButton text={referenceId} label="Copy reference" />
            <span className="error-reference-hint">
              {' '}
              If this keeps happening, send this reference to an administrator.
            </span>
          </p>
        )}
        {shortDetail && <p className="ad-section-note">Details: {shortDetail}</p>}
        <div className="hero-actions">
          {onRetry && (
            <button type="button" className="btn btn-primary btn-sm" onClick={onRetry}>
              Try again
            </button>
          )}
          {onGoHome && (
            <button type="button" className="btn btn-secondary btn-sm" onClick={onGoHome}>
              Go to the Dashboard
            </button>
          )}
        </div>
      </div>
    </div>
  )
}

export default ErrorFallback
