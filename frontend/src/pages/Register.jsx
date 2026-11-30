import React, { useState } from 'react'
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
    <div className="auth-container max-w-md mx-auto my-12 p-8 bg-paper border border-stone-300 shadow-newspaper">
      <div className="border-b-2 border-stone-800 pb-4 mb-6 text-center">
        <h1 className="font-serif text-3xl font-bold tracking-tight text-stone-900">Create Account</h1>
        <p className="font-sans text-xs uppercase tracking-widest text-stone-600 mt-1">Join Parallax Research Network</p>
      </div>

      {error && (
        <div className="mb-4 p-3 bg-red-50 border border-red-300 text-red-700 text-sm font-sans">
          {error}
        </div>
      )}

      <form onSubmit={handleSubmit} className="space-y-4 font-sans text-sm">
        <div>
          <label className="block text-xs uppercase tracking-wider text-stone-700 font-semibold mb-1">
            Display Name / Title
          </label>
          <input
            type="text"
            required
            value={displayName}
            onChange={(e) => setDisplayName(e.target.value)}
            className="w-full px-3 py-2 bg-stone-50 border border-stone-300 focus:outline-none focus:border-stone-800"
            placeholder="Jane Doe (Lead Analyst)"
          />
        </div>

        <div>
          <label className="block text-xs uppercase tracking-wider text-stone-700 font-semibold mb-1">
            Email Address
          </label>
          <input
            type="email"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            className="w-full px-3 py-2 bg-stone-50 border border-stone-300 focus:outline-none focus:border-stone-800"
            placeholder="analyst@parallax.news"
          />
        </div>

        <div>
          <label className="block text-xs uppercase tracking-wider text-stone-700 font-semibold mb-1">
            Password (Min 8 Characters)
          </label>
          <input
            type="password"
            required
            minLength={8}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            className="w-full px-3 py-2 bg-stone-50 border border-stone-300 focus:outline-none focus:border-stone-800"
            placeholder="••••••••"
          />
        </div>

        <button
          type="submit"
          disabled={loading}
          className="w-full py-2.5 bg-stone-900 hover:bg-stone-800 text-stone-100 font-serif font-bold uppercase tracking-wider transition-colors disabled:opacity-50"
        >
          {loading ? 'Creating Account...' : 'Complete Registration'}
        </button>
      </form>

      <div className="mt-6 pt-4 border-t border-stone-200 text-center font-sans text-xs text-stone-600">
        <span>Already have an account? </span>
        <button
          onClick={() => onNavigate('login')}
          className="text-stone-900 font-bold hover:underline"
        >
          Sign In
        </button>
      </div>
    </div>
  )
}

export default Register
