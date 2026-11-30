import React, { createContext, useContext, useState, useEffect, useCallback } from 'react'

const AuthContext = createContext(null)

const AUTH_STORAGE_KEY = 'parallax_auth'

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null)
  const [token, setToken] = useState(null)
  const [refreshToken, setRefreshToken] = useState(null)
  const [loading, setLoading] = useState(true)

  // Initialize from localStorage
  useEffect(() => {
    try {
      const stored = localStorage.getItem(AUTH_STORAGE_KEY)
      if (stored) {
        const parsed = JSON.parse(stored)
        setUser(parsed.user)
        setToken(parsed.token)
        setRefreshToken(parsed.refreshToken)
      }
    } catch (e) {
      console.error('Failed to parse auth storage', e)
    } finally {
      setLoading(false)
    }
  }, [])

  const login = useCallback(async (email, password) => {
    const res = await fetch('/api/v1/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email, password }),
    })
    if (!res.ok) {
      const errorData = await res.json().catch(() => ({}))
      throw new Error(errorData.detail || 'Login failed')
    }
    const data = await res.json()
    setUser(data.user)
    setToken(data.access_token)
    setRefreshToken(data.refresh_token)
    localStorage.setItem(
      AUTH_STORAGE_KEY,
      JSON.stringify({
        user: data.user,
        token: data.access_token,
        refreshToken: data.refresh_token,
      })
    )
    return data.user
  }, [])

  const register = useCallback(async (email, password, displayName) => {
    const res = await fetch('/api/v1/auth/register', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email, password, display_name: displayName }),
    })
    if (!res.ok) {
      const errorData = await res.json().catch(() => ({}))
      throw new Error(errorData.detail || 'Registration failed')
    }
    // Automatically log in after registration
    return login(email, password)
  }, [login])

  const logout = useCallback(async () => {
    if (refreshToken) {
      try {
        await fetch('/api/v1/auth/logout', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ refresh_token: refreshToken }),
        })
      } catch (e) {
        // Ignore network errors on logout
      }
    }
    setUser(null)
    setToken(null)
    setRefreshToken(null)
    localStorage.removeItem(AUTH_STORAGE_KEY)
  }, [refreshToken])

  const authFetch = useCallback(
    async (url, options = {}) => {
      const headers = { ...options.headers }
      if (token) {
        headers['Authorization'] = `Bearer ${token}`
      }
      return fetch(url, { ...options, headers })
    },
    [token]
  )

  const value = {
    user,
    token,
    refreshToken,
    loading,
    isAdmin: user?.role === 'ADMIN',
    isAuthenticated: !!user,
    login,
    register,
    logout,
    authFetch,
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
