import React, { useEffect, useRef, useState } from 'react'
import { useAuth } from '../context/AuthContext'

/**
 * Official Google Identity Services Sign-In Button Component.
 *
 * Security behavior:
 * - Renders ONLY when both frontend VITE_GOOGLE_CLIENT_ID and backend
 *   `google_oauth_enabled` are configured with a valid Google OAuth Client ID.
 * - Sends ONLY the signed Google ID token (`credential`) to POST /api/v1/auth/google.
 * - Contains ZERO simulated/mock account pickers or fallback profile forms.
 * - Automatically hides itself cleanly when Google OAuth is disabled.
 */
export function GoogleSignInButton({ onSuccess, onMfaChallenge, text = 'Continue with Google' }) {
  const { loginWithGoogle, authConfig } = useAuth()
  const googleButtonRef = useRef(null)
  const [error, setError] = useState(null)

  const envClientId = (import.meta.env.VITE_GOOGLE_CLIENT_ID || '').trim()
  const effectiveClientId = authConfig?.google_oauth_enabled
    ? (envClientId || authConfig.google_client_id || '')
    : ''
  const isAvailable = Boolean(authConfig?.google_oauth_enabled && effectiveClientId)

  useEffect(() => {
    if (!isAvailable || !window.google?.accounts?.id || !googleButtonRef.current) {
      return undefined
    }

    const handleCredentialResponse = async (response) => {
      if (!response?.credential) {
        setError('Google did not return a valid identity credential.')
        return
      }
      setError(null)
      try {
        const user = await loginWithGoogle(response.credential)
        if (onSuccess) onSuccess(user)
      } catch (err) {
        if (err.mfaRequired && onMfaChallenge) {
          onMfaChallenge(err.mfaToken)
          return
        }
        setError(err.message || 'Google authentication failed.')
      }
    }

    try {
      window.google.accounts.id.initialize({
        client_id: effectiveClientId,
        callback: handleCredentialResponse,
        auto_select: false,
        cancel_on_tap_outside: true,
      })

      googleButtonRef.current.innerHTML = ''
      window.google.accounts.id.renderButton(googleButtonRef.current, {
        theme: 'filled_black',
        size: 'large',
        width: 320,
        text: text.includes('Sign up') ? 'signup_with' : 'signin_with',
        shape: 'rectangular',
        logo_alignment: 'left',
      })
    } catch {
      setError('Unable to initialize Google Sign-In SDK.')
    }

    return undefined
  }, [isAvailable, effectiveClientId, loginWithGoogle, onSuccess, onMfaChallenge, text])

  if (!isAvailable) {
    return null
  }

  return (
    <div style={{ width: '100%', display: 'flex', flexDirection: 'column', alignItems: 'flex-start' }}>
      <div ref={googleButtonRef} style={{ marginBottom: '0.5rem' }} />
      {error && (
        <p role="alert" style={{ color: 'var(--color-danger)', fontSize: '0.75rem', marginTop: '0.25rem' }}>
          {error}
        </p>
      )}
    </div>
  )
}

export default GoogleSignInButton
