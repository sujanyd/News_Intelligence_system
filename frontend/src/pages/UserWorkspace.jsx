import React, { useState, useEffect, useCallback } from 'react'
import PageHeader from '../components/PageHeader'
import Card from '../components/Card'
import StatusBadge from '../components/StatusBadge'
import EmptyState from '../components/EmptyState'
import LoadingState from '../components/LoadingState'
import AlertMessage from '../components/AlertMessage'
import { useAuth } from '../context/AuthContext'

export function UserWorkspace({ onNavigate }) {
  const { user, authFetch, isAuthenticated, logout, updateLocalUser } = useAuth()
  const [activeSubTab, setActiveSubTab] = useState('bookmarks')
  const [bookmarks, setBookmarks] = useState([])
  const [collections, setCollections] = useState([])
  const [notes, setNotes] = useState([])
  const [feedbackList, setFeedbackList] = useState([])
  const [preferences, setPreferences] = useState(null)

  const [newCollectionName, setNewCollectionName] = useState('')
  const [newCollectionDesc, setNewCollectionDesc] = useState('')
  const [newFeedbackMessage, setNewFeedbackMessage] = useState('')
  const [feedbackCategory, setFeedbackCategory] = useState('general')

  const [displayName, setDisplayName] = useState(user?.display_name || '')
  const [mfaSetup, setMfaSetup] = useState(null)
  const [mfaCode, setMfaCode] = useState('')
  const [deletePassword, setDeletePassword] = useState('')
  const [deleteConfirm, setDeleteConfirm] = useState('')

  const [loading, setLoading] = useState(false)
  const [statusMsg, setStatusMsg] = useState(null)
  const [errorMsg, setErrorMsg] = useState(null)

  const loadBookmarks = useCallback(async () => {
    setLoading(true)
    setErrorMsg(null)
    try {
      const res = await authFetch('/api/v1/workspace/bookmarks')
      if (!res.ok) throw new Error('Unable to load saved bookmarks.')
      setBookmarks(await res.json())
    } catch (e) {
      setErrorMsg(e.message)
    } finally {
      setLoading(false)
    }
  }, [authFetch])

  const loadCollections = useCallback(async () => {
    setLoading(true)
    setErrorMsg(null)
    try {
      const res = await authFetch('/api/v1/workspace/collections')
      if (!res.ok) throw new Error('Unable to load research collections.')
      setCollections(await res.json())
    } catch (e) {
      setErrorMsg(e.message)
    } finally {
      setLoading(false)
    }
  }, [authFetch])

  const loadNotes = useCallback(async () => {
    setLoading(true)
    setErrorMsg(null)
    try {
      const res = await authFetch('/api/v1/workspace/notes')
      if (!res.ok) throw new Error('Unable to load private notes.')
      setNotes(await res.json())
    } catch (e) {
      setErrorMsg(e.message)
    } finally {
      setLoading(false)
    }
  }, [authFetch])

  const loadFeedback = useCallback(async () => {
    setLoading(true)
    setErrorMsg(null)
    try {
      const res = await authFetch('/api/v1/workspace/feedback/my')
      if (!res.ok) throw new Error('Unable to load submitted feedback.')
      setFeedbackList(await res.json())
    } catch (e) {
      setErrorMsg(e.message)
    } finally {
      setLoading(false)
    }
  }, [authFetch])

  const loadPreferences = useCallback(async () => {
    setLoading(true)
    setErrorMsg(null)
    try {
      const res = await authFetch('/api/v1/workspace/preferences')
      if (!res.ok) throw new Error('Unable to load preferences.')
      setPreferences(await res.json())
    } catch (e) {
      setErrorMsg(e.message)
    } finally {
      setLoading(false)
    }
  }, [authFetch])

  useEffect(() => {
    if (!isAuthenticated) return
    if (activeSubTab === 'bookmarks') loadBookmarks()
    else if (activeSubTab === 'collections') loadCollections()
    else if (activeSubTab === 'notes') loadNotes()
    else if (activeSubTab === 'feedback') loadFeedback()
    else if (activeSubTab === 'settings') loadPreferences()
  }, [activeSubTab, isAuthenticated, loadBookmarks, loadCollections, loadNotes, loadFeedback, loadPreferences])

  const handleCreateCollection = async (e) => {
    e.preventDefault()
    if (!newCollectionName.trim()) return
    setErrorMsg(null)
    try {
      const res = await authFetch('/api/v1/workspace/collections', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name: newCollectionName.trim(),
          description: newCollectionDesc.trim() || null,
        }),
      })
      if (!res.ok) {
        const err = await res.json().catch(() => ({}))
        throw new Error(err.detail || 'Could not create collection.')
      }
      setNewCollectionName('')
      setNewCollectionDesc('')
      loadCollections()
      setStatusMsg('Research collection created successfully.')
    } catch (e) {
      setErrorMsg(e.message)
    }
  }

  const handleDeleteCollection = async (collectionId) => {
    if (!window.confirm('Delete this research collection? Articles themselves will remain intact.')) return
    setErrorMsg(null)
    try {
      const res = await authFetch(`/api/v1/workspace/collections/${collectionId}`, { method: 'DELETE' })
      if (!res.ok) throw new Error('Could not delete collection.')
      setStatusMsg('Collection deleted.')
      loadCollections()
    } catch (e) {
      setErrorMsg(e.message)
    }
  }

  const handleDeleteNote = async (noteId) => {
    setErrorMsg(null)
    try {
      const res = await authFetch(`/api/v1/workspace/notes/${noteId}`, { method: 'DELETE' })
      if (!res.ok) throw new Error('Could not delete note.')
      setStatusMsg('Private note deleted.')
      loadNotes()
    } catch (e) {
      setErrorMsg(e.message)
    }
  }

  const handleSubmitFeedback = async (e) => {
    e.preventDefault()
    if (!newFeedbackMessage.trim()) return
    setErrorMsg(null)
    try {
      const res = await authFetch('/api/v1/workspace/feedback', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          category: feedbackCategory,
          message: newFeedbackMessage.trim(),
        }),
      })
      if (!res.ok) throw new Error('Failed to submit feedback.')
      setNewFeedbackMessage('')
      loadFeedback()
      setStatusMsg('Feedback report submitted to editorial triage.')
    } catch (e) {
      setErrorMsg(e.message)
    }
  }

  const handleRemoveBookmark = async (articleId) => {
    setErrorMsg(null)
    try {
      const res = await authFetch(`/api/v1/workspace/bookmarks/${articleId}`, { method: 'DELETE' })
      if (!res.ok) throw new Error('Failed to remove bookmark.')
      loadBookmarks()
    } catch (e) {
      setErrorMsg(e.message)
    }
  }

  const handleSaveProfile = async (e) => {
    e.preventDefault()
    setErrorMsg(null)
    try {
      const res = await authFetch('/api/v1/workspace/profile', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ display_name: displayName.trim() }),
      })
      if (!res.ok) throw new Error('Failed to update profile.')
      const data = await res.json()
      updateLocalUser({ display_name: data.display_name })
      setStatusMsg('Profile updated.')
    } catch (e) {
      setErrorMsg(e.message)
    }
  }

  const handleSavePreferences = async (patch) => {
    setErrorMsg(null)
    try {
      const res = await authFetch('/api/v1/workspace/preferences', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(patch),
      })
      if (!res.ok) throw new Error('Failed to update preferences.')
      setPreferences(await res.json())
      setStatusMsg('Preferences saved.')
    } catch (e) {
      setErrorMsg(e.message)
    }
  }

  const handleSetupMfa = async () => {
    setErrorMsg(null)
    try {
      const res = await authFetch('/api/v1/auth/mfa/setup', { method: 'POST' })
      if (!res.ok) throw new Error('Unable to initialize MFA setup.')
      setMfaSetup(await res.json())
      setStatusMsg('Add the secret below to your authenticator app and enter a 6-digit code to activate MFA.')
    } catch (e) {
      setErrorMsg(e.message)
    }
  }

  const handleEnableMfa = async (e) => {
    e.preventDefault()
    setErrorMsg(null)
    try {
      const res = await authFetch('/api/v1/auth/mfa/enable', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ code: mfaCode.trim() }),
      })
      const data = await res.json().catch(() => ({}))
      if (!res.ok) throw new Error(data.detail || 'Invalid MFA code.')
      setMfaSetup(null)
      setMfaCode('')
      updateLocalUser({ mfa_enabled: true })
      setStatusMsg('Two-factor authentication (TOTP MFA) is now active.')
    } catch (e) {
      setErrorMsg(e.message)
    }
  }

  const handleExportData = async () => {
    setErrorMsg(null)
    try {
      const res = await authFetch('/api/v1/workspace/export')
      if (!res.ok) throw new Error('Failed to export personal data.')
      const payload = await res.json()
      const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' })
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = `parallax-personal-data-${user?.id || 'export'}.json`
      a.click()
      URL.revokeObjectURL(url)
      setStatusMsg('Personal data export downloaded.')
    } catch (e) {
      setErrorMsg(e.message)
    }
  }

  const handleDeleteAccount = async (e) => {
    e.preventDefault()
    if (deleteConfirm !== 'DELETE') {
      setErrorMsg("Type 'DELETE' in the confirmation field to permanently delete your account.")
      return
    }
    setErrorMsg(null)
    try {
      const res = await authFetch('/api/v1/workspace/account', {
        method: 'DELETE',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          password: deletePassword || null,
          confirm_text: deleteConfirm,
        }),
      })
      const data = await res.json().catch(() => ({}))
      if (!res.ok) throw new Error(data.detail || 'Account deletion failed.')
      await logout()
      onNavigate('dashboard')
    } catch (e) {
      setErrorMsg(e.message)
    }
  }

  if (!isAuthenticated) {
    return (
      <div style={{ maxWidth: '480px', margin: '3rem auto' }}>
        <Card title="Workspace Locked" subtitle="Authentication required">
          <p style={{ color: 'var(--color-text-secondary)', marginBottom: '1.25rem' }}>
            Please sign in to access your saved bookmarks, personal research collections, and private notes.
          </p>
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => onNavigate('login')}
          >
            Sign In
          </button>
        </Card>
      </div>
    )
  }

  return (
    <div className="workspace-page" style={{ display: 'flex', flexDirection: 'column', gap: '1.5rem' }}>
      <PageHeader
        title="Personal Research Workspace"
        description={`Logged in as ${user?.display_name || user?.email} (${user?.role})`}
        badge={<StatusBadge variant="success">{user?.mfa_enabled ? 'MFA Active' : 'Active Session'}</StatusBadge>}
        action={
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.5rem' }}>
            <button
              type="button"
              className={`btn ${activeSubTab === 'bookmarks' ? 'btn-primary' : 'btn-secondary'}`}
              onClick={() => setActiveSubTab('bookmarks')}
            >
              Bookmarks ({bookmarks.length})
            </button>
            <button
              type="button"
              className={`btn ${activeSubTab === 'collections' ? 'btn-primary' : 'btn-secondary'}`}
              onClick={() => setActiveSubTab('collections')}
            >
              Collections ({collections.length})
            </button>
            <button
              type="button"
              className={`btn ${activeSubTab === 'notes' ? 'btn-primary' : 'btn-secondary'}`}
              onClick={() => setActiveSubTab('notes')}
            >
              Private Notes ({notes.length})
            </button>
            <button
              type="button"
              className={`btn ${activeSubTab === 'feedback' ? 'btn-primary' : 'btn-secondary'}`}
              onClick={() => setActiveSubTab('feedback')}
            >
              Feedback
            </button>
            <button
              type="button"
              className={`btn ${activeSubTab === 'settings' ? 'btn-primary' : 'btn-secondary'}`}
              onClick={() => setActiveSubTab('settings')}
            >
              Profile &amp; Privacy
            </button>
          </div>
        }
      />

      {statusMsg && <AlertMessage type="success" message={statusMsg} />}
      {errorMsg && <AlertMessage type="error" title="Workspace Error:" message={errorMsg} />}

      {loading && <LoadingState message="Loading your personal workspace…" />}

      {/* Bookmarks Tab */}
      {activeSubTab === 'bookmarks' && !loading && (
        <Card title="Saved Bookmarks" subtitle="Articles pinned for fast reference and analysis">
          {bookmarks.length === 0 ? (
            <EmptyState
              title="No Bookmarks Saved"
              message="You haven't bookmarked any articles yet. Browse articles and pin them for research."
              action={
                <button
                  type="button"
                  className="btn btn-primary"
                  onClick={() => onNavigate('articles')}
                >
                  Explore Articles
                </button>
              }
            />
          ) : (
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(300px, 1fr))', gap: '1rem' }}>
              {bookmarks.map((bm) => (
                <div
                  key={bm.id}
                  style={{
                    padding: '1.25rem',
                    border: '1px solid var(--color-border)',
                    borderRadius: 'var(--radius-md)',
                    backgroundColor: 'rgba(var(--surface-tint-rgb), 0.2)',
                    display: 'flex',
                    flexDirection: 'column',
                    justifyContent: 'space-between',
                  }}
                >
                  <div>
                    <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.75rem', color: 'var(--color-text-muted)', marginBottom: '0.5rem' }}>
                      <span>{bm.article_publisher || 'Publisher'}</span>
                      <span>{new Date(bm.created_at).toLocaleDateString()}</span>
                    </div>
                    <h3 style={{ fontSize: '1rem', fontWeight: 'bold', color: 'var(--color-text-primary)', marginBottom: '0.5rem' }}>
                      {bm.article_title || `Article #${bm.article_id}`}
                    </h3>
                  </div>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: '1rem', paddingTop: '0.75rem', borderTop: '1px solid var(--color-border)' }}>
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={() => onNavigate('articles', { articleId: bm.article_id })}
                    >
                      View Intelligence →
                    </button>
                    <button
                      type="button"
                      className="btn btn-ghost btn-sm"
                      onClick={() => handleRemoveBookmark(bm.article_id)}
                      style={{ color: 'var(--color-danger)' }}
                    >
                      Remove
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </Card>
      )}

      {/* Collections Tab */}
      {activeSubTab === 'collections' && !loading && (
        <Card title="Thematic Research Folders" subtitle="Group articles into multi-source comparison binders">
          <form onSubmit={handleCreateCollection} style={{ display: 'flex', flexWrap: 'wrap', gap: '0.75rem', marginBottom: '1.5rem' }}>
            <input
              type="text"
              className="form-input"
              aria-label="New Collection Name"
              placeholder="New Collection Name (e.g., Geopolitical Defense 2026)"
              value={newCollectionName}
              onChange={(e) => setNewCollectionName(e.target.value)}
              style={{ flex: '1 1 240px' }}
              required
            />
            <input
              type="text"
              className="form-input"
              aria-label="Collection Description"
              placeholder="Optional description"
              value={newCollectionDesc}
              onChange={(e) => setNewCollectionDesc(e.target.value)}
              style={{ flex: '1 1 220px' }}
            />
            <button type="submit" className="btn btn-primary">
              Create Folder
            </button>
          </form>

          {collections.length === 0 ? (
            <EmptyState
              title="No Research Folders"
              message="Create a collection above to group articles across multiple publishers."
            />
          ) : (
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))', gap: '1rem' }}>
              {collections.map((col) => (
                <div
                  key={col.id}
                  style={{
                    padding: '1.25rem',
                    border: '1px solid var(--color-border)',
                    borderRadius: 'var(--radius-md)',
                    backgroundColor: 'rgba(var(--surface-tint-rgb), 0.2)',
                    display: 'flex',
                    flexDirection: 'column',
                    justifyContent: 'space-between',
                  }}
                >
                  <div>
                    <StatusBadge variant="info">{col.article_count} Articles</StatusBadge>
                    <h3 style={{ fontSize: '1.125rem', fontWeight: 'bold', color: 'var(--color-text-primary)', margin: '0.5rem 0' }}>
                      {col.name}
                    </h3>
                    <p style={{ fontSize: '0.8125rem', color: 'var(--color-text-secondary)', marginBottom: '0.75rem' }}>
                      {col.description || 'No description provided.'}
                    </p>
                  </div>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: '0.75rem', color: 'var(--color-text-muted)', paddingTop: '0.75rem', borderTop: '1px solid var(--color-border)' }}>
                    <span>Created {new Date(col.created_at).toLocaleDateString()}</span>
                    <button
                      type="button"
                      className="btn btn-ghost btn-sm"
                      style={{ color: 'var(--color-danger)' }}
                      onClick={() => handleDeleteCollection(col.id)}
                    >
                      Delete
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </Card>
      )}

      {/* Private Notes Tab */}
      {activeSubTab === 'notes' && !loading && (
        <Card title="Private Research Notes" subtitle="Visible strictly to your account — never shared with other users or administrators">
          {notes.length === 0 ? (
            <EmptyState
              title="No Private Notes"
              message="Your private article annotations will appear here once created."
            />
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem' }}>
              {notes.map((n) => (
                <div
                  key={n.id}
                  style={{
                    padding: '1rem',
                    border: '1px solid var(--color-border)',
                    borderRadius: 'var(--radius-md)',
                    backgroundColor: 'rgba(var(--surface-tint-rgb), 0.2)',
                  }}
                >
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.5rem' }}>
                    <strong style={{ fontSize: '0.875rem' }}>Article #{n.article_id}</strong>
                    <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'center' }}>
                      <span style={{ fontSize: '0.75rem', color: 'var(--color-text-muted)' }}>
                        {new Date(n.created_at).toLocaleString()}
                      </span>
                      <button
                        type="button"
                        className="btn btn-ghost btn-sm"
                        style={{ color: 'var(--color-danger)' }}
                        onClick={() => handleDeleteNote(n.id)}
                      >
                        Delete
                      </button>
                    </div>
                  </div>
                  <p style={{ color: 'var(--color-text-secondary)', fontSize: '0.875rem', margin: 0 }}>{n.note}</p>
                </div>
              ))}
            </div>
          )}
        </Card>
      )}

      {/* Feedback Tab */}
      {activeSubTab === 'feedback' && !loading && (
        <Card title="Submit Discrepancy or Feedback" subtitle="Notify editors of inaccurate framing, missed duplicates, or content removal requests">
          <form onSubmit={handleSubmitFeedback} style={{ display: 'flex', flexDirection: 'column', gap: '1rem', maxWidth: '600px' }}>
            <div>
              <label htmlFor="fb-cat" className="form-label">Feedback Category</label>
              <select
                id="fb-cat"
                className="form-input"
                value={feedbackCategory}
                onChange={(e) => setFeedbackCategory(e.target.value)}
              >
                <option value="inaccurate_analysis">Inaccurate Tone / Framing Analysis</option>
                <option value="incorrect_grouping">Incorrect Event Grouping</option>
                <option value="duplicate_bug">Missed Duplicate Article</option>
                <option value="removal_request">Publisher Content Removal Request</option>
                <option value="general">General Suggestion or Bug</option>
              </select>
            </div>

            <div>
              <label htmlFor="fb-msg" className="form-label">Explanation &amp; Evidence</label>
              <textarea
                id="fb-msg"
                className="form-input"
                rows={4}
                required
                value={newFeedbackMessage}
                onChange={(e) => setNewFeedbackMessage(e.target.value)}
                placeholder="Describe the discrepancy, affected article URL, or suggested correction…"
              />
            </div>

            <button type="submit" className="btn btn-primary" style={{ alignSelf: 'flex-start' }}>
              Submit Report
            </button>
          </form>

          {feedbackList.length > 0 && (
            <div style={{ marginTop: '2rem', borderTop: '1px solid var(--color-border)', paddingTop: '1.5rem' }}>
              <h3 style={{ fontSize: '1rem', fontWeight: 'bold', marginBottom: '1rem' }}>Your Submitted Reports</h3>
              <div style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem' }}>
                {feedbackList.map((fb) => (
                  <div
                    key={fb.id}
                    style={{
                      padding: '1rem',
                      border: '1px solid var(--color-border)',
                      borderRadius: 'var(--radius-md)',
                      backgroundColor: 'rgba(var(--surface-tint-rgb), 0.15)',
                    }}
                  >
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                      <strong style={{ textTransform: 'capitalize' }}>{fb.category.replace('_', ' ')}</strong>
                      <StatusBadge variant={fb.status === 'resolved' ? 'success' : 'warning'}>{fb.status}</StatusBadge>
                    </div>
                    <p style={{ color: 'var(--color-text-secondary)', fontSize: '0.875rem', margin: '0.5rem 0' }}>{fb.message}</p>
                    {fb.resolution_notes && (
                      <div style={{ fontSize: '0.75rem', color: 'var(--color-success)', marginTop: '0.25rem' }}>
                        <strong>Editorial Note:</strong> {fb.resolution_notes}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}
        </Card>
      )}

      {/* Profile, MFA & Data Privacy Tab */}
      {activeSubTab === 'settings' && !loading && (
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(320px, 1fr))', gap: '1.5rem' }}>
          <Card title="Account Profile &amp; Preferences" subtitle="Update display name and personal settings">
            <form onSubmit={handleSaveProfile} style={{ display: 'flex', flexDirection: 'column', gap: '1rem', marginBottom: '1.5rem' }}>
              <div>
                <label htmlFor="ws-display-name" className="form-label">Display Name</label>
                <input
                  id="ws-display-name"
                  type="text"
                  className="form-input"
                  value={displayName}
                  onChange={(e) => setDisplayName(e.target.value)}
                  minLength={2}
                  required
                />
              </div>
              <button type="submit" className="btn btn-primary btn-sm" style={{ alignSelf: 'flex-start' }}>
                Save Display Name
              </button>
            </form>

            {preferences && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem', paddingTop: '1rem', borderTop: '1px solid var(--color-border)' }}>
                <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', fontSize: '0.875rem' }}>
                  <input
                    type="checkbox"
                    checked={preferences.personalization_enabled}
                    onChange={(e) => handleSavePreferences({ personalization_enabled: e.target.checked })}
                  />
                  Enable workspace personalization
                </label>
                <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', fontSize: '0.875rem' }}>
                  <input
                    type="checkbox"
                    checked={preferences.email_notifications}
                    onChange={(e) => handleSavePreferences({ email_notifications: e.target.checked })}
                  />
                  Enable email notifications (when email delivery is active)
                </label>
              </div>
            )}
          </Card>

          <Card title="Two-Factor Authentication (TOTP MFA)" subtitle="Protect your account with an authenticator app">
            <p style={{ fontSize: '0.875rem', color: 'var(--color-text-secondary)', marginBottom: '1rem' }}>
              Status: <strong>{user?.mfa_enabled ? 'Enabled' : 'Disabled'}</strong>
            </p>
            {!user?.mfa_enabled && !mfaSetup && (
              <button type="button" className="btn btn-primary btn-sm" onClick={handleSetupMfa}>
                Set Up Authenticator App
              </button>
            )}
            {mfaSetup && (
              <form onSubmit={handleEnableMfa} style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem' }}>
                <div style={{ fontSize: '0.75rem', fontFamily: 'var(--font-family-mono)', padding: '0.75rem', border: '1px solid var(--color-border)', borderRadius: 'var(--radius-sm)', wordBreak: 'break-all' }}>
                  Secret: {mfaSetup.secret}
                </div>
                <input
                  type="text"
                  className="form-input"
                  aria-label="Enter 6-digit TOTP code"
                  placeholder="Enter 6-digit code from app"
                  value={mfaCode}
                  onChange={(e) => setMfaCode(e.target.value)}
                  required
                />
                <button type="submit" className="btn btn-primary btn-sm" style={{ alignSelf: 'flex-start' }}>
                  Confirm &amp; Enable MFA
                </button>
              </form>
            )}
          </Card>

          <Card title="Personal Data Export &amp; Account Deletion" subtitle="Exercise your data portability and erasure rights">
            <div style={{ marginBottom: '1.25rem' }}>
              <p style={{ fontSize: '0.8125rem', color: 'var(--color-text-secondary)', marginBottom: '0.75rem' }}>
                Download a JSON archive of your profile, preferences, bookmarks, collections, private notes, and feedback.
              </p>
              <button type="button" className="btn btn-secondary btn-sm" onClick={handleExportData}>
                Export My Data (JSON)
              </button>
            </div>

            <form onSubmit={handleDeleteAccount} style={{ paddingTop: '1rem', borderTop: '1px solid var(--color-border)', display: 'flex', flexDirection: 'column', gap: '0.75rem' }}>
              <strong style={{ color: 'var(--color-danger)', fontSize: '0.875rem' }}>Danger Zone: Delete Account</strong>
              <input
                type="password"
                className="form-input"
                aria-label="Current password to confirm deletion"
                placeholder="Current password"
                value={deletePassword}
                onChange={(e) => setDeletePassword(e.target.value)}
              />
              <input
                type="text"
                className="form-input"
                aria-label="Type DELETE to confirm"
                placeholder="Type DELETE to confirm"
                value={deleteConfirm}
                onChange={(e) => setDeleteConfirm(e.target.value)}
                required
              />
              <button type="submit" className="btn btn-secondary btn-sm" style={{ color: 'var(--color-danger)', alignSelf: 'flex-start' }}>
                Permanently Delete Account
              </button>
            </form>
          </Card>
        </div>
      )}
    </div>
  )
}

export default UserWorkspace
