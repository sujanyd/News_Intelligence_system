import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import React from 'react'
import Card from '../components/Card'
import { apiPost, ApiError } from '../api/client'
import { registerApiAuthHandlers, clearApiAuthHandlers } from '../api/authBridge'
import { isTrustedApiOrigin } from '../api/config'

function fakeResponse(status, bodyText) {
  return {
    ok: status >= 200 && status < 300,
    status,
    text: async () => bodyText,
  }
}

afterEach(() => {
  clearApiAuthHandlers()
  vi.unstubAllGlobals()
  vi.unstubAllEnvs()
  vi.resetModules()
})

describe('Phase 1 Critical Frontend Repairs (BUG-006 & BUG-007)', () => {
  it('BUG-006: attaches Bearer token and credentials to trusted API requests', async () => {
    registerApiAuthHandlers({
      getAccessToken: () => 'admin-jwt-token',
      refreshAccessToken: async () => null,
    })
    const fakeFetch = vi.fn().mockResolvedValue(fakeResponse(201, '{"id":99,"name":"Verified Press"}'))
    vi.stubGlobal('fetch', fakeFetch)

    const result = await apiPost('/api/sources', { name: 'Verified Press', base_url: 'https://verified.example' })
    expect(result.id).toBe(99)

    const [, opts] = fakeFetch.mock.calls[0]
    expect(opts.headers.Authorization).toBe('Bearer admin-jwt-token')
    expect(opts.credentials).toBe('include')
  })

  it('BUG-006: retries at most ONCE on 401 after silent token refresh (prevents infinite loops)', async () => {
    let currentToken = 'expired-jwt'
    const refreshMock = vi.fn(async () => {
      currentToken = 'fresh-jwt'
      return currentToken
    })
    registerApiAuthHandlers({
      getAccessToken: () => currentToken,
      refreshAccessToken: refreshMock,
    })

    const fakeFetch = vi
      .fn()
      .mockResolvedValueOnce(fakeResponse(401, '{"detail":"Expired"}'))
      .mockResolvedValueOnce(fakeResponse(401, '{"detail":"Still unauthorized"}'))
    vi.stubGlobal('fetch', fakeFetch)

    const err = await apiPost('/api/ingestion/run', {}).catch((e) => e)
    expect(err).toBeInstanceOf(ApiError)
    expect(err.status).toBe(401)
    expect(refreshMock).toHaveBeenCalledTimes(1)
    expect(fakeFetch).toHaveBeenCalledTimes(2)
  })

  it('BUG-006: rejects untrusted external origins for credential attachment', () => {
    expect(isTrustedApiOrigin('/api/v1/sources')).toBe(true)
    expect(isTrustedApiOrigin('http://backend.test/api/sources')).toBe(true)
    expect(isTrustedApiOrigin('https://untrusted-evil.example/steal')).toBe(false)
    expect(isTrustedApiOrigin('//untrusted-evil.example/steal')).toBe(false)
    expect(isTrustedApiOrigin('javascript:alert(1)')).toBe(false)
  })

  it('BUG-006: Card renders action prop so Admin Portal Trigger Manual Ingestion button is visible', () => {
    const onTrigger = vi.fn()
    render(
      <Card
        title="RSS Ingestion Jobs"
        action={<button type="button" onClick={onTrigger}>Trigger Manual Ingestion</button>}
      >
        <p>History</p>
      </Card>
    )
    const btn = screen.getByRole('button', { name: 'Trigger Manual Ingestion' })
    expect(btn).toBeDefined()
    fireEvent.click(btn)
    expect(onTrigger).toHaveBeenCalledTimes(1)
  })

  it('BUG-007: supports same-origin "/" API configuration for Docker/Nginx production builds', async () => {
    vi.stubEnv('VITE_API_BASE_URL', '/')
    vi.resetModules()
    const freshConfig = await import('../api/config')
    const freshClient = await import('../api/client')

    expect(freshConfig.IS_SAME_ORIGIN_API).toBe(true)
    expect(freshConfig.HAS_API_CONFIG).toBe(true)
    expect(freshConfig.getApiEndpoint('/api/v1/auth/config')).toBe('/api/v1/auth/config')

    const fakeFetch = vi.fn().mockResolvedValue(fakeResponse(200, '{"status":"ok"}'))
    vi.stubGlobal('fetch', fakeFetch)
    const res = await freshClient.apiGet('/api/sources')
    expect(res).toEqual({ status: 'ok' })
    expect(fakeFetch.mock.calls[0][0]).toBe('/api/sources')
  })
})
