import React, { useState } from 'react'
import PageHeader from '../components/PageHeader'
import Card from '../components/Card'
import FormField from '../components/FormField'
import AlertMessage from '../components/AlertMessage'
import { useAuth } from '../context/AuthContext'

export function Login({ onNavigate }) {
  const { login } = useAuth()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState(null)
  const [loading, setLoading] = useState(false)

  const handleSubmit = async (e) => {
    e.preventDefault()
    setError(null)
    setLoading(true)
    try {
      const user = await login(email, password)
      if (user.role === 'ADMIN') {
        onNavigate('admin')
      } else {
        onNavigate('workspace')
      }
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="page-login">
      <PageHeader
        title="Sign In"
        description="Authenticate to access your saved bookmarks, personal research collections, and administrative controls."
      />

      <div style={{ maxWidth: '640px', margin: '0 auto' }}>
        <Card
          title="Analyst Credentials"
          subtitle="Enter your email and password"
        >
          {error && (
            <div style={{ marginBottom: '1.25rem' }}>
              <AlertMessage type="error" title="Sign In Error:" message={error} />
            </div>
          )}

          <form onSubmit={handleSubmit} style={{ display: 'flex', flexDirection: 'column', gap: '1.25rem' }}>
            <FormField
              id="login-email"
              label="Email Address"
              type="email"
              required
              value={email}
              onChange={setEmail}
              placeholder="e.g. admin@parallax.news"
            />

            <FormField
              id="login-password"
              label="Password"
              type="password"
              required
              value={password}
              onChange={setPassword}
              placeholder="••••••••"
            />

            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginTop: '0.75rem', paddingTop: '1rem', borderTop: '1px solid var(--color-border)' }}>
              <button
                type="submit"
                className="btn btn-primary"
                disabled={loading}
              >
                {loading ? 'Authenticating…' : 'Sign In'}
              </button>

              <div style={{ fontSize: '0.8125rem', color: 'var(--color-text-secondary)' }}>
                <span>Need an account? </span>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={() => onNavigate('register')}
                  style={{ marginLeft: '0.5rem' }}
                >
                  Create Account
                </button>
              </div>
            </div>
          </form>
        </Card>
      </div>
    </div>
  )
}

export default Login
