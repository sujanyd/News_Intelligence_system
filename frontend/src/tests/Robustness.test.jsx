import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import React from 'react'
import ErrorBoundary from '../components/ErrorBoundary'
import LongText from '../components/LongText'
import ThemeToggle from '../components/ThemeToggle'
import Articles from '../pages/Articles'
import { hashToPage } from '../utils/pageUrl'

// A component that fails while it is drawn, until "isBroken" is switched off
let isBroken = true
function Fragile() {
  if (isBroken) throw new Error('Cannot read this page')
  return <p>The page works</p>
}

describe('ErrorBoundary', () => {
  afterEach(() => {
    isBroken = true
    vi.restoreAllMocks()
  })

  it('shows a message instead of a blank screen when a page fails to draw', () => {
    vi.spyOn(console, 'error').mockImplementation(() => {}) // React logs the error: keep the test output clean
    render(
      <ErrorBoundary>
        <Fragile />
      </ErrorBoundary>
    )
    expect(screen.getByRole('alert').textContent).toContain('This page could not be shown.')
    expect(screen.getByText(/Cannot read this page/)).toBeDefined()
  })

  it('draws the page again with "Try again"', () => {
    vi.spyOn(console, 'error').mockImplementation(() => {})
    render(
      <ErrorBoundary>
        <Fragile />
      </ErrorBoundary>
    )
    isBroken = false // the cause is gone
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(screen.getByText('The page works')).toBeDefined()
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('offers the way back to the Dashboard', () => {
    vi.spyOn(console, 'error').mockImplementation(() => {})
    const onGoHome = vi.fn()
    render(
      <ErrorBoundary onGoHome={onGoHome}>
        <Fragile />
      </ErrorBoundary>
    )
    fireEvent.click(screen.getByRole('button', { name: 'Go to the Dashboard' }))
    expect(onGoHome).toHaveBeenCalled()
  })

  it('shows a working page unchanged', () => {
    isBroken = false
    render(
      <ErrorBoundary>
        <Fragile />
      </ErrorBoundary>
    )
    expect(screen.getByText('The page works')).toBeDefined()
  })
})

describe('LongText', () => {
  it('shows a short text in full, without a button', () => {
    render(<LongText text="A short article." />)
    expect(screen.getByText('A short article.')).toBeDefined()
    expect(screen.queryByRole('button')).toBeNull()
  })

  it('folds a very long text and opens it on request', () => {
    const longText = 'word '.repeat(2000) // 10,000 characters
    const { container } = render(<LongText text={longText} />)
    expect(container.querySelector('p').textContent.length).toBe(3001) // 3000 + "…"

    fireEvent.click(screen.getByRole('button', { name: /Show the full text \(10,000 characters\)/ }))
    expect(container.querySelector('p').textContent.length).toBe(10000)

    fireEvent.click(screen.getByRole('button', { name: 'Show less' }))
    expect(container.querySelector('p').textContent.length).toBe(3001)
  })
})

describe('IDs in the page address', () => {
  it('keeps valid IDs as numbers', () => {
    expect(hashToPage('#/articles?articleId=12&sourceId=3').params).toEqual({ articleId: 12, sourceId: 3 })
  })

  it('drops IDs that are not usable', () => {
    for (const bad of ['abc', '-1', '0', '1.5', '99999999999999999999999', '2147483648', '%3Cscript%3E', '']) {
      expect(hashToPage(`#/articles?articleId=${bad}`)).toEqual({ tab: 'articles', params: null })
    }
    // The other settings of the address are kept
    expect(hashToPage('#/stories?name=event&eventId=abc').params).toEqual({ name: 'event' })
  })
})

describe('ThemeToggle with a view transition', () => {
  afterEach(() => {
    delete document.startViewTransition
    delete document.documentElement.dataset.theme
  })

  it('handles a cancelled transition (fast clicking) without an unhandled error', async () => {
    // What the browser does when a new transition starts before the last one ended
    const skipped = () => Promise.reject(new Error('Transition was skipped'))
    const transitions = []
    document.startViewTransition = (update) => {
      update()
      const transition = { ready: skipped(), finished: skipped() }
      vi.spyOn(transition.ready, 'catch')
      vi.spyOn(transition.finished, 'catch')
      transitions.push(transition)
      return transition
    }
    render(<ThemeToggle />)
    fireEvent.click(screen.getByRole('button', { name: /Switch to/ }))

    expect(transitions).toHaveLength(1)
    expect(transitions[0].ready.catch).toHaveBeenCalled()
    expect(transitions[0].finished.catch).toHaveBeenCalled()
    expect(['light', 'dark']).toContain(document.documentElement.dataset.theme)
  })
})

describe('Articles search box', () => {
  it('limits how much text can be typed', async () => {
    render(<Articles />)
    await screen.findByRole('table')
    expect(screen.getByLabelText('Search by title').maxLength).toBe(200)
  })
})
