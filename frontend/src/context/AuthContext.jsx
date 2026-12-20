import React, { createContext, useContext, useState, useEffect, useCallback, useRef } from 'react'
import { HAS_API_CONFIG, getApiEndpoint, isTrustedApiOrigin } from '../api/config'
import { registerApiAuthHandlers, clearApiAuthHandlers } from '../api/authBridge'

const AuthContext = createContext(null)

// Only non-sensitive display metadata & short-lived access token live in sessionStorage;
// long-lived refresh tokens are NEVER stored in localStorage (managed via HttpOnly cookies).
const SESSION_KEY = 'parallax_session_v2'

function readCookie(name) {
  if (typeof document === 'undefined') return ''
  const match = document.cookie.match(new RegExp(`(?:^|; )${name}=([^;]*)`))
  return match ? decodeURIComponent(match[1]) : ''
}

function readInitialSession() {
  try {
    // Clean up any legacy localStorage token blob from earlier versions
    if (typeof localStorage !== 'undefined' && localStorage.getItem('parallax_auth')) {
      localStorage.removeItem('parallax_auth')
    }
    const stored = typeof sessionStorage !== 'undefined' ? sessionStorage.getItem(SESSION_KEY) : null
    if (stored) {
      const parsed = JSON.parse(stored)
      return { user: parsed.user || null, token: parsed.token || null }
    }
  } catch {
    // Ignore storage parse errors
  }
  return { user: null, token: null }
}

function persistSession(user, token) {
  try {
    if (typeof sessionStorage === 'undefined') return
    if (user && token) {
      sessionStorage.setItem(SESSION_KEY, JSON.stringify({ user, token }))
    } else {
      sessionStorage.removeItem(SESSION_KEY)
    }
  } catch {
    // Ignore storage quota errors
  }
}

export function AuthProvider({ children }) {
  const initial = readInitialSession()
  const [user, setUser] = useState(initial.user)
  const [token, setToken] = useState(initial.token)
  const tokenRef = useRef(initial.token)
  const refreshPromiseRef = useRef(null)
  const [loading, setLoading] = useState(false)
  const [authConfig, setAuthConfig] = useState({
    google_oauth_enabled: false,
    google_client_id: null,
    email_delivery_configured: false,
  })

  // Discover backend auth feature flags (never fails app startup if backend is unreachable)
  useEffect(() => {
    let active = true
    if (!HAS_API_CONFIG) return undefined
    const endpoint = getApiEndpoint('/api/v1/auth/config')
    if (!endpoint) return undefined
    fetch(endpoint)
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (active && data) setAuthConfig(data)
      })
      .catch(() => {})
    return () => {
      active = false
    }
  }, [])

  const applyAuthResponse = useCallback((data) => {
    tokenRef.current = data.access_token
    setUser(data.user)
    setToken(data.access_token)
    persistSession(data.user, data.access_token)
    return data.user
  }, [])

  const clearAuth = useCallback(() => {
    tokenRef.current = null
    setUser(null)
    setToken(null)
    persistSession(null, null)
  }, [])

  // Single-flight refresh mutex prevents concurrent 401 storms from triggering replay revocation
  const refreshSession = useCallback(async () => {
    if (refreshPromiseRef.current) {
      return refreshPromiseRef.current
    }
    const promise = (async () => {
      try {
        const endpoint = getApiEndpoint('/api/v1/auth/refresh')
        if (!isTrustedApiOrigin(endpoint)) {
          clearAuth()
          return null
        }
        const csrf = readCookie('parallax_csrf_token')
        const res = await fetch(endpoint, {
          method: 'POST',
          credentials: 'include',
          headers: {
            'Content-Type': 'application/json',
            ...(csrf ? { 'X-CSRF-Token': csrf } : {}),
          },
          body: JSON.stringify({}),
        })
        if (!res.ok) {
          clearAuth()
          return null
        }
        const data = await res.json()
        applyAuthResponse(data)
        return data.access_token
      } catch {
        clearAuth()
        return null
      } finally {
        refreshPromiseRef.current = null
      }
    })()
    refreshPromiseRef.current = promise
    return promise
  }, [applyAuthResponse, clearAuth])

  // Keep shared API client bridge synchronized with in-memory access token & refresh mutex
  useEffect(() => {
    tokenRef.current = token
  }, [token])

  useEffect(() => {
    registerApiAuthHandlers({
      getAccessToken: () => tokenRef.current,
      refreshAccessToken: refreshSession,
    })
    return () => {
      clearApiAuthHandlers()
    }
  }, [refreshSession])

  const login = useCallback(async (email, password, mfaCode = null) => {
    setLoading(true)
    try {
      const endpoint = getApiEndpoint('/api/v1/auth/login')
      const payload = mfaCode ? { email, password, mfa_code: mfaCode } : { email, password }
      const res = await fetch(endpoint, {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      })
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}))
        if (res.status === 403 && errorData?.detail?.mfa_required) {
          const err = new Error(errorData.detail.message || 'MFA verification required.')
          err.mfaRequired = true
          err.mfaToken = errorData.detail.mfa_token
          throw err
        }
        const detail = typeof errorData.detail === 'string'
          ? errorData.detail
          : 'Login failed. Please verify your credentials.'
        throw new Error(detail)
      }
      const data = await res.json()
      return applyAuthResponse(data)
    } finally {
      setLoading(false)
    }
  }, [applyAuthResponse])

  const verifyMfaChallenge = useCallback(async (mfaToken, code) => {
    setLoading(true)
    try {
      const endpoint = getApiEndpoint('/api/v1/auth/mfa/verify')
      const res = await fetch(endpoint, {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ mfa_token: mfaToken, code }),
      })
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}))
        throw new Error(errorData.detail || 'Invalid MFA verification code.')
      }
      const data = await res.json()
      return applyAuthResponse(data)
    } finally {
      setLoading(false)
    }
  }, [applyAuthResponse])

  const register = useCallback(async (email, password, displayName) => {
    const endpoint = getApiEndpoint('/api/v1/auth/register')
    const res = await fetch(endpoint, {
      method: 'POST',
      credentials: 'include',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email, password, display_name: displayName }),
    })
    if (!res.ok) {
      const errorData = await res.json().catch(() => ({}))
      throw new Error(errorData.detail || 'Registration failed.')
    }
    return login(email, password)
  }, [login])

  const loginWithGoogle = useCallback(async (credential) => {
    const endpoint = getApiEndpoint('/api/v1/auth/google')
    const res = await fetch(endpoint, {
      method: 'POST',
      credentials: 'include',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ credential }),
    })
    if (!res.ok) {
      const errorData = await res.json().catch(() => ({}))
      if (res.status === 403 && errorData?.detail?.mfa_required) {
        const err = new Error(errorData.detail.message || 'MFA verification required.')
        err.mfaRequired = true
        err.mfaToken = errorData.detail.mfa_token
        throw err
      }
      throw new Error(
        typeof errorData.detail === 'string' ? errorData.detail : 'Google authentication failed.'
      )
    }
    const data = await res.json()
    return applyAuthResponse(data)
  }, [applyAuthResponse])

  const logout = useCallback(async () => {
    try {
      const endpoint = getApiEndpoint('/api/v1/auth/logout')
      const csrf = readCookie('parallax_csrf_token')
      await fetch(endpoint, {
        method: 'POST',
        credentials: 'include',
        headers: {
          'Content-Type': 'application/json',
          ...(csrf ? { 'X-CSRF-Token': csrf } : {}),
        },
        body: JSON.stringify({}),
      })
    } catch {
      // Clear local session regardless of network failure
    }
    clearAuth()
  }, [clearAuth])

  const authFetch = useCallback(
    async (url, options = {}) => {
      const fullUrl = url.startsWith('http')
        ? url
        : getApiEndpoint(url.startsWith('/api') ? url : `/api/v1${url.startsWith('/') ? url : `/${url}`}`)

      if (!isTrustedApiOrigin(fullUrl)) {
        throw new Error('Blocked authenticated request to untrusted origin.')
      }

      const activeBearer = tokenRef.current
      const buildHeaders = (bearer) => ({
        ...options.headers,
        ...(bearer ? { Authorization: `Bearer ${bearer}` } : {}),
      })

      let res = await fetch(fullUrl, {
        ...options,
        credentials: 'include',
        headers: buildHeaders(activeBearer),
      })

      // Attempt at most ONE silent cookie-based refresh on 401 before signing out
      if (res.status === 401 && activeBearer) {
        const refreshedToken = await refreshSession()
        if (refreshedToken) {
          res = await fetch(fullUrl, {
            ...options,
            credentials: 'include',
            headers: buildHeaders(refreshedToken),
          })
        }
      }
      return res
    },
    [refreshSession]
  )

  const updateLocalUser = useCallback((patch) => {
    setUser((prev) => {
      if (!prev) return prev
      const updated = { ...prev, ...patch }
      persistSession(updated, token)
      return updated
    })
  }, [token])

  const value = {
    user,
    token,
    loading,
    authConfig,
    isAdmin: user?.role === 'ADMIN',
    isAuthenticated: !!user,
    login,
    verifyMfaChallenge,
    register,
    loginWithGoogle,
    refreshSession,
    logout,
    authFetch,
    updateLocalUser,
  }

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth() {
  const context = useContext(AuthContext)
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider')
  }
  return context
}

export function useOptionalAuth() {
  return useContext(AuthContext)
}
