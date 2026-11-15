import { describe, it, expect } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import React from 'react'
import App from '../App'
import { API_BASE_URL, getApiEndpoint } from '../api/config'

describe('Parallax - Dashboard & Navigation Tests', () => {
  it('renders the application layout and the site name in header', () => {
    render(<App />)
    // The name is in the header, the sidebar and the nameplate
    expect(screen.getByRole('heading', { level: 2, name: 'Parallax' })).toBeDefined()
    expect(screen.getAllByText('Parallax').length).toBeGreaterThanOrEqual(3)
    // The footer still says what the project is
    expect(screen.getByText('News Bias and Framing Analysis System')).toBeDefined()
  })

  it('renders all 5 primary navigation items in sidebar', () => {
    const { container } = render(<App />)
    expect(container.querySelector('#nav-dashboard')).toBeDefined()
    expect(container.querySelector('#nav-articles')).toBeDefined()
    expect(container.querySelector('#nav-sources')).toBeDefined()
    expect(container.querySelector('#nav-comparisons')).toBeDefined()
    expect(container.querySelector('#nav-reports')).toBeDefined()
  })

  it('renders the metric cards on Dashboard', async () => {
    render(<App />)
    expect(screen.getByText('Total articles')).toBeDefined()
    expect(screen.getByText('News sources')).toBeDefined()
    expect(screen.getByText('Stories and events')).toBeDefined()
    expect(screen.getByText('Comparable stories')).toBeDefined()
    // Mock mode: stories / events, comparable stories, comparisons, reports and
    // flagged articles need the real backend, so their cards say so
    expect((await screen.findAllByText('Needs the real backend')).length).toBe(5)
  })

  it('renders the recent articles section with articles from the API', async () => {
    render(<App />)
    expect(screen.getByText('Front Page')).toBeDefined()
    expect(await screen.findByRole('list', { name: 'Most recent articles' })).toBeDefined()
  })

  it('opens the Articles page from the dashboard "View all articles" button', async () => {
    render(<App />)
    fireEvent.click(screen.getByRole('button', { name: 'View all articles' }))
    expect(screen.getByRole('heading', { level: 1, name: 'Articles' })).toBeDefined()
    await screen.findByRole('table', { name: 'List of articles' })
  })

  it('navigates seamlessly across all views when sidebar links are clicked', () => {
    const { container } = render(<App />)

    // Initial page is Dashboard
    expect(screen.getByRole('heading', { level: 1, name: 'Dashboard' })).toBeDefined()

    // Navigate to Articles
    fireEvent.click(container.querySelector('#nav-articles'))
    expect(screen.getByRole('heading', { level: 1, name: 'Articles' })).toBeDefined()

    // Navigate to Sources
    fireEvent.click(container.querySelector('#nav-sources'))
    expect(screen.getByRole('heading', { level: 1, name: 'News Sources' })).toBeDefined()

    // Navigate to Comparisons
    fireEvent.click(container.querySelector('#nav-comparisons'))
    expect(screen.getByRole('heading', { level: 1, name: 'Comparisons' })).toBeDefined()

    // Navigate to Reports
    fireEvent.click(container.querySelector('#nav-reports'))
    expect(screen.getByRole('heading', { level: 1, name: 'Reports' })).toBeDefined()

    // Navigate back to Dashboard
    fireEvent.click(container.querySelector('#nav-dashboard'))
    expect(screen.getByRole('heading', { level: 1, name: 'Dashboard' })).toBeDefined()
  })

  it('toggles mobile sidebar drawer when hamburger button is clicked', () => {
    const { container } = render(<App />)
    const toggleBtn = screen.getByLabelText('Toggle navigation menu')
    const sidebar = container.querySelector('.app-sidebar')

    expect(sidebar.classList.contains('mobile-open')).toBe(false)
    fireEvent.click(toggleBtn)
    expect(sidebar.classList.contains('mobile-open')).toBe(true)

    const closeBtn = screen.getByLabelText('Close navigation sidebar')
    fireEvent.click(closeBtn)
    expect(sidebar.classList.contains('mobile-open')).toBe(false)
  })

  it('displays the configured API base URL', () => {
    render(<App />)
    const apiPills = screen.getAllByText(new RegExp(API_BASE_URL, 'i'))
    expect(apiPills.length).toBeGreaterThan(0)
  })

  it('properly formats API endpoints in api/config', () => {
    expect(API_BASE_URL).toBeDefined()
    const endpoint = getApiEndpoint('/api/v1/health')
    expect(endpoint).toBe(`${API_BASE_URL.replace(/\/+$/, '')}/api/v1/health`)
  })
})

describe('Stories navigation', () => {
  it('opens the Stories page from the sidebar and explains that it needs the real backend', () => {
    const { container } = render(<App />)
    fireEvent.click(container.querySelector('#nav-stories'))
    expect(screen.getByRole('heading', { level: 1, name: 'Stories' })).toBeDefined()
    // Tests run in mock mode, which has no sample stories on purpose
    expect(screen.getByText('Stories need the real backend.')).toBeDefined()
  })
})
