import React, { useState } from 'react'
import PageHeader from '../components/PageHeader'
import Card from '../components/Card'
import FormField from '../components/FormField'
import AlertMessage from '../components/AlertMessage'
import GoogleSignInButton from '../components/GoogleSignInButton'
import { useAuth } from '../context/AuthContext'

export function Register({ onNavigate }) {
  const { register, authConfig } = useAuth()
  const [displayName, setDisplayName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState(null)
  const [loading, setLoading] = useState(false)

  const handleSubmit = async (e) => {
    e.preventDefault()
    setError(null)
    if (password.length < 8) {
      setError('Password must be at least 8 characters long.')
      return
    }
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

  const showGoogle = Boolean(authConfig?.google_oauth_enabled)

  return (
    <div className="page-register">
      <PageHeader
        title="Create Account"
        description="Join the Parallax News Intelligence Platform to access personal workspaces, multi-article collections, and editorial triage."
      />

      <Card
        title="Account Details"
        subtitle={
          showGoogle
            ? 'Sign up with your Google account or fill in your analyst profile'
            : 'Fill in your analyst profile to create an account'
        }
      >
        {error && (
          <div style={{ marginBottom: '1.25rem' }}>
            <AlertMessage type="error" title="Registration Error:" message={error} />
          </div>
        )}

        {showGoogle && (
          <>
            <div style={{ maxWidth: '720px', marginBottom: '1.25rem' }}>
              <GoogleSignInButton
                text="Sign up with Google"
                onSuccess={() => onNavigate('workspace')}
              />
            </div>

            <div style={{ display: 'flex', alignItems: 'center', gap: '1rem', margin: '0.5rem 0 1.25rem', maxWidth: '720px' }}>
              <div style={{ flex: 1, height: '1px', backgroundColor: 'var(--color-border)' }} />
              <span style={{ fontSize: '0.75rem', textTransform: 'uppercase', letterSpacing: '0.05em', color: 'var(--color-text-muted)' }}>
                or create with email
              </span>
              <div style={{ flex: 1, height: '1px', backgroundColor: 'var(--color-border)' }} />
            </div>
          </>
        )}

        <form onSubmit={handleSubmit} style={{ display: 'flex', flexDirection: 'column', gap: '1.25rem', maxWidth: '720px' }}>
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

          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: '0.75rem', marginTop: '0.75rem', paddingTop: '1rem', borderTop: '1px solid var(--color-border)' }}>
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
  )
}

export default Register
