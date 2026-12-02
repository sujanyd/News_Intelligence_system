import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import React from 'react'
import { AuthProvider } from '../context/AuthContext'
import Login from '../pages/Login'
import Register from '../pages/Register'
import UserWorkspace from '../pages/UserWorkspace'
import AdminPortal from '../pages/AdminPortal'

describe('Pre-Production Frontend Auth, Google Preparation, and Portal Security Tests', () => {
  const originalFetch = global.fetch

  beforeEach(() => {
    sessionStorage.clear()
    localStorage.clear()
  })

  afterEach(() => {
    global.fetch = originalFetch
    vi.restoreAllMocks()
  })

  it('hides Google Sign-In button completely when backend reports google_oauth_enabled=false', async () => {
    global.fetch = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({
        google_oauth_enabled: false,
        google_client_id: null,
        email_delivery_configured: false,
      }),
    })

    render(
      <AuthProvider>
        <Login onNavigate={vi.fn()} />
      </AuthProvider>
    )

    expect(screen.getByRole('heading', { name: 'Sign In' })).toBeDefined()
    expect(screen.queryByText(/Sign in with Google/i)).toBeNull()
    expect(screen.queryByText(/or continue with email/i)).toBeNull()
  })

  it('renders MFA challenge form when backend responds with 403 mfa_required', async () => {
    global.fetch = vi.fn().mockImplementation((url) => {
      if (String(url).includes('/auth/config')) {
        return Promise.resolve({
          ok: true,
          json: async () => ({ google_oauth_enabled: false, email_delivery_configured: false }),
        })
      }
      if (String(url).includes('/auth/login')) {
        return Promise.resolve({
          ok: false,
          status: 403,
          json: async () => ({
            detail: {
              message: 'MFA verification required.',
              mfa_required: true,
              mfa_token: 'challenge.jwt.token',
            },
          }),
        })
      }
      return Promise.resolve({ ok: true, json: async () => ({}) })
    })

    render(
      <AuthProvider>
        <Login onNavigate={vi.fn()} />
      </AuthProvider>
    )

    fireEvent.change(screen.getByLabelText(/Email Address/i), { target: { value: 'admin@parallax.news' } })
    fireEvent.change(screen.getByLabelText(/Password/i), { target: { value: 'StrongPass123!' } })
    fireEvent.click(screen.getByRole('button', { name: 'Sign In' }))

    await waitFor(() => {
      expect(screen.getByText('Two-Factor Authentication')).toBeDefined()
    })
    expect(screen.getByLabelText(/Authenticator 6-Digit Code/i)).toBeDefined()
  })

  it('never stores refresh_token in localStorage after login', async () => {
    global.fetch = vi.fn().mockImplementation((url) => {
      if (String(url).includes('/auth/config')) {
        return Promise.resolve({
          ok: true,
          json: async () => ({ google_oauth_enabled: false, email_delivery_configured: false }),
        })
      }
      return Promise.resolve({
        ok: true,
        json: async () => ({
          access_token: 'short.lived.access',
          refresh_token: 'long.lived.secret.refresh',
          token_type: 'bearer',
          expires_in: 900,
          user: { id: 1, email: 'user@example.com', display_name: 'User', role: 'USER', mfa_enabled: false },
        }),
      })
    })

    const onNavigate = vi.fn()
    render(
      <AuthProvider>
        <Login onNavigate={onNavigate} />
      </AuthProvider>
    )

    fireEvent.change(screen.getByLabelText(/Email Address/i), { target: { value: 'user@example.com' } })
    fireEvent.change(screen.getByLabelText(/Password/i), { target: { value: 'StrongPass123!' } })
    fireEvent.click(screen.getByRole('button', { name: 'Sign In' }))

    await waitFor(() => {
      expect(onNavigate).toHaveBeenCalledWith('workspace')
    })

    expect(localStorage.getItem('parallax_auth')).toBeNull()
    expect(JSON.stringify(localStorage)).not.toContain('long.lived.secret.refresh')
    expect(sessionStorage.getItem('parallax_session_v2')).not.toContain('long.lived.secret.refresh')
  })

  it('blocks unauthenticated visitors from UserWorkspace and AdminPortal', () => {
    render(
      <AuthProvider>
        <UserWorkspace onNavigate={vi.fn()} />
        <AdminPortal onNavigate={vi.fn()} />
      </AuthProvider>
    )

    expect(screen.getByText('Workspace Locked')).toBeDefined()
    expect(screen.getByText('Restricted Area')).toBeDefined()
  })

  it('renders live telemetry in AdminPortal with zero hardcoded port/table text', async () => {
    sessionStorage.setItem(
      'parallax_session_v2',
      JSON.stringify({
        user: { id: 1, email: 'admin@parallax.news', display_name: 'Admin', role: 'ADMIN', mfa_enabled: true },
        token: 'admin.jwt.token',
      })
    )

    global.fetch = vi.fn().mockImplementation((url) => {
      if (String(url).includes('/admin/overview')) {
        return Promise.resolve({
          ok: true,
          json: async () => ({
            total_users: 7,
            active_users: 6,
            suspended_users: 1,
            total_articles: 224,
            total_events: 20,
            total_sources: 67,
            active_sources: 67,
            ingestion_jobs_24h: 4,
            failed_jobs_24h: 0,
            total_bookmarks: 12,
            total_collections: 3,
            pending_feedback_count: 2,
            ai_requests_24h: 19,
            ai_estimated_cost_24h: 0.0,
            database_status: 'connected',
            database_dialect: 'postgresql',
            database_table_count: 36,
            qdrant_status: 'connected',
            qdrant_vector_count: 53,
            embedding_provider: 'sentence-transformers',
            embedding_dimensions: 384,
            scheduler_enabled: true,
            scheduler_running: true,
            scheduler_interval_minutes: 60,
            google_oauth_enabled: false,
            email_delivery_configured: false,
            maintenance_mode: false,
          }),
        })
      }
      return Promise.resolve({ ok: true, json: async () => ({}) })
    })

    render(
      <AuthProvider>
        <AdminPortal onNavigate={vi.fn()} />
      </AuthProvider>
    )

    await waitFor(() => {
      expect(screen.getByText('Live Runtime Infrastructure')).toBeDefined()
    })
    expect(screen.getByText(/Primary Database \(postgresql\)/i)).toBeDefined()
    expect(screen.getByText(/53 vectors/i)).toBeDefined()
    expect(screen.queryByText(/Connected on port 5432/i)).toBeNull()
  })

  it('validates minimum password length on Register page', () => {
    render(
      <AuthProvider>
        <Register onNavigate={vi.fn()} />
      </AuthProvider>
    )
    fireEvent.change(screen.getByLabelText(/Display Name/i), { target: { value: 'New Analyst' } })
    fireEvent.change(screen.getByLabelText(/Email Address/i), { target: { value: 'new@example.com' } })
    fireEvent.change(screen.getByLabelText(/Password/i), { target: { value: 'short' } })
    fireEvent.click(screen.getByRole('button', { name: 'Complete Registration' }))
    expect(screen.getByText(/at least 8 characters/i)).toBeDefined()
  })
})
