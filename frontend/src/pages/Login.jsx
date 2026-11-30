import React, { useState } from 'react'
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
    <div style={{ maxWidth: '440px', margin: '3rem auto', padding: '0 1rem' }}>
      <Card
        title="Sign In"
        subtitle="Access Parallax Intelligence & Research Workspace"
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
            placeholder="analyst@parallax.news"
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

          <button
            type="submit"
            className="btn btn-primary"
            disabled={loading}
            style={{ width: '100%', marginTop: '0.5rem', justifyContent: 'center' }}
          >
            {loading ? 'Authenticating…' : 'Sign In'}
          </button>
        </form>

        <div style={{ marginTop: '1.5rem', paddingTop: '1rem', borderTop: '1px solid var(--color-border)', textAlign: 'center', fontSize: '0.8125rem', color: 'var(--color-text-secondary)' }}>
          <span>Need an analyst account? </span>
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={() => onNavigate('register')}
            style={{ display: 'inline', padding: '0.2rem 0.4rem', color: 'var(--color-primary)' }}
          >
            Create an Account
          </button>
        </div>
      </Card>
    </div>
  )
}

export default Login
