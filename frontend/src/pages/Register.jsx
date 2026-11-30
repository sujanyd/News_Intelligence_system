import React, { useState } from 'react'
import Card from '../components/Card'
import FormField from '../components/FormField'
import AlertMessage from '../components/AlertMessage'
import { useAuth } from '../context/AuthContext'

export function Register({ onNavigate }) {
  const { register } = useAuth()
  const [displayName, setDisplayName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState(null)
  const [loading, setLoading] = useState(false)

  const handleSubmit = async (e) => {
    e.preventDefault()
    setError(null)
    setLoading(true)
    try {
      await register(email, password, displayName)
      onNavigate('workspace')
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  return (
    <div style={{ maxWidth: '480px', margin: '3rem auto', padding: '0 1rem' }}>
      <Card
        title="Create Account"
        subtitle="Join the Parallax News Intelligence Platform"
      >
        {error && (
          <div style={{ marginBottom: '1.25rem' }}>
            <AlertMessage type="error" title="Registration Error:" message={error} />
          </div>
        )}

        <form onSubmit={handleSubmit} style={{ display: 'flex', flexDirection: 'column', gap: '1.25rem' }}>
          <FormField
            id="register-name"
            label="Display Name / Title"
            type="text"
            required
            value={displayName}
            onChange={setDisplayName}
            placeholder="Jane Doe (Lead Analyst)"
          />

          <FormField
            id="register-email"
            label="Email Address"
            type="email"
            required
            value={email}
            onChange={setEmail}
            placeholder="analyst@parallax.news"
          />

          <FormField
            id="register-password"
            label="Password (min 8 characters)"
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
            {loading ? 'Registering Account…' : 'Complete Registration'}
          </button>
        </form>

        <div style={{ marginTop: '1.5rem', paddingTop: '1rem', borderTop: '1px solid var(--color-border)', textAlign: 'center', fontSize: '0.8125rem', color: 'var(--color-text-secondary)' }}>
          <span>Already have an account? </span>
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={() => onNavigate('login')}
            style={{ display: 'inline', padding: '0.2rem 0.4rem', color: 'var(--color-primary)' }}
          >
            Sign In
          </button>
        </div>
      </Card>
    </div>
  )
}

export default Register
