import React, { useState } from 'react'
import PageHeader from '../components/PageHeader'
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
    <div className="page-register">
      <PageHeader
        title="Create Account"
        description="Join the Parallax News Intelligence Platform to access personal workspaces, multi-article collections, and editorial triage."
      />

      <div style={{ maxWidth: '640px', margin: '0 auto' }}>
        <Card
          title="Account Details"
          subtitle="Fields marked * are required"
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
              placeholder="e.g. Jane Doe (Lead Analyst)"
            />

            <FormField
              id="register-email"
              label="Email Address"
              type="email"
              required
              value={email}
              onChange={setEmail}
              placeholder="e.g. analyst@example.com"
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

            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginTop: '0.75rem', paddingTop: '1rem', borderTop: '1px solid var(--color-border)' }}>
              <button
                type="submit"
                className="btn btn-primary"
                disabled={loading}
              >
                {loading ? 'Registering Account…' : 'Complete Registration'}
              </button>

              <div style={{ fontSize: '0.8125rem', color: 'var(--color-text-secondary)' }}>
                <span>Already have an account? </span>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={() => onNavigate('login')}
                  style={{ marginLeft: '0.5rem' }}
                >
                  Sign In
                </button>
              </div>
            </div>
          </form>
        </Card>
      </div>
    </div>
  )
}

export default Register
