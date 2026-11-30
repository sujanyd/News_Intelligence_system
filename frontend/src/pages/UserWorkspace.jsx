import React, { useState, useEffect } from 'react'
import PageHeader from '../components/PageHeader'
import Card from '../components/Card'
import StatusBadge from '../components/StatusBadge'
import EmptyState from '../components/EmptyState'
import LoadingState from '../components/LoadingState'
import AlertMessage from '../components/AlertMessage'
import FormField from '../components/FormField'
import { useAuth } from '../context/AuthContext'

export function UserWorkspace({ onNavigate }) {
  const { user, authFetch, isAuthenticated } = useAuth()
  const [activeSubTab, setActiveSubTab] = useState('bookmarks')
  const [bookmarks, setBookmarks] = useState([])
  const [collections, setCollections] = useState([])
  const [feedbackList, setFeedbackList] = useState([])
  const [newCollectionName, setNewCollectionName] = useState('')
  const [newFeedbackMessage, setNewFeedbackMessage] = useState('')
  const [feedbackCategory, setFeedbackCategory] = useState('general')
  const [loading, setLoading] = useState(false)
  const [statusMsg, setStatusMsg] = useState(null)

  useEffect(() => {
    if (!isAuthenticated) return

    if (activeSubTab === 'bookmarks') {
      loadBookmarks()
    } else if (activeSubTab === 'collections') {
      loadCollections()
    } else if (activeSubTab === 'feedback') {
      loadFeedback()
    }
  }, [activeSubTab, isAuthenticated])

  const loadBookmarks = async () => {
    setLoading(true)
    try {
      const res = await authFetch('/api/v1/workspace/bookmarks')
      if (res.ok) setBookmarks(await res.json())
    } catch (e) {
      console.error(e)
    } finally {
      setLoading(false)
    }
  }

  const loadCollections = async () => {
    setLoading(true)
    try {
      const res = await authFetch('/api/v1/workspace/collections')
      if (res.ok) setCollections(await res.json())
    } catch (e) {
      console.error(e)
    } finally {
      setLoading(false)
    }
  }

  const loadFeedback = async () => {
    setLoading(true)
    try {
      const res = await authFetch('/api/v1/workspace/feedback/my')
      if (res.ok) setFeedbackList(await res.json())
    } catch (e) {
      console.error(e)
    } finally {
      setLoading(false)
    }
  }

  const handleCreateCollection = async (e) => {
    e.preventDefault()
    if (!newCollectionName.trim()) return
    try {
      const res = await authFetch('/api/v1/workspace/collections', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: newCollectionName.trim() }),
      })
      if (res.ok) {
        setNewCollectionName('')
        loadCollections()
        setStatusMsg('Collection folder created successfully.')
      }
    } catch (e) {
      console.error(e)
    }
  }

  const handleSubmitFeedback = async (e) => {
    e.preventDefault()
    if (!newFeedbackMessage.trim()) return
    try {
      const res = await authFetch('/api/v1/workspace/feedback', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          category: feedbackCategory,
          message: newFeedbackMessage.trim(),
        }),
      })
      if (res.ok) {
        setNewFeedbackMessage('')
        loadFeedback()
        setStatusMsg('Feedback report submitted to editorial triage.')
      }
    } catch (e) {
      console.error(e)
    }
  }

  const handleRemoveBookmark = async (articleId) => {
    try {
      await authFetch(`/api/v1/workspace/bookmarks/${articleId}`, { method: 'DELETE' })
      loadBookmarks()
    } catch (e) {
      console.error(e)
    }
  }

  if (!isAuthenticated) {
    return (
      <div style={{ maxWidth: '480px', margin: '3rem auto' }}>
        <Card title="Workspace Locked" subtitle="Authentication required">
          <p style={{ color: 'var(--color-text-secondary)', marginBottom: '1.25rem' }}>
            Please sign in to access your saved bookmarks, personal research collections, and notes.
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
        badge={<StatusBadge variant="success">Active Session</StatusBadge>}
        action={
          <div style={{ display: 'flex', gap: '0.5rem' }}>
            <button
              type="button"
              className={`btn ${activeSubTab === 'bookmarks' ? 'btn-primary' : 'btn-secondary'}`}
              onClick={() => setActiveSubTab('bookmarks')}
            >
              Saved Bookmarks ({bookmarks.length})
            </button>
            <button
              type="button"
              className={`btn ${activeSubTab === 'collections' ? 'btn-primary' : 'btn-secondary'}`}
              onClick={() => setActiveSubTab('collections')}
            >
              Research Folders ({collections.length})
            </button>
            <button
              type="button"
              className={`btn ${activeSubTab === 'feedback' ? 'btn-primary' : 'btn-secondary'}`}
              onClick={() => setActiveSubTab('feedback')}
            >
              Discrepancy Reports
            </button>
          </div>
        }
      />

      {statusMsg && (
        <AlertMessage type="success" message={statusMsg} />
      )}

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
          <form onSubmit={handleCreateCollection} style={{ display: 'flex', gap: '0.75rem', marginBottom: '1.5rem' }}>
            <input
              type="text"
              className="form-input"
              placeholder="New Collection Name (e.g., Geopolitical Defense 2026)"
              value={newCollectionName}
              onChange={(e) => setNewCollectionName(e.target.value)}
              style={{ flex: 1 }}
              required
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
                  }}
                >
                  <StatusBadge variant="info">{col.article_count} Articles</StatusBadge>
                  <h3 style={{ fontSize: '1.125rem', fontWeight: 'bold', color: 'var(--color-text-primary)', margin: '0.5rem 0' }}>
                    {col.name}
                  </h3>
                  <p style={{ fontSize: '0.8125rem', color: 'var(--color-text-secondary)', marginBottom: '0.75rem' }}>
                    {col.description || 'No description provided.'}
                  </p>
                  <div style={{ fontSize: '0.75rem', color: 'var(--color-text-muted)' }}>
                    Created {new Date(col.created_at).toLocaleDateString()}
                  </div>
                </div>
              ))}
            </div>
          )}
        </Card>
      )}

      {/* Feedback Tab */}
      {activeSubTab === 'feedback' && !loading && (
        <Card title="Submit Discrepancy or Feedback" subtitle="Notify editors of inaccurate framing, missed duplicates, or bugs">
          <form onSubmit={handleSubmitFeedback} style={{ display: 'flex', flexDirection: 'column', gap: '1rem', maxWidth: '600px' }}>
            <div>
              <label htmlFor="fb-cat" className="form-label">
                Feedback Category
              </label>
              <select
                id="fb-cat"
                className="form-input"
                value={feedbackCategory}
                onChange={(e) => setFeedbackCategory(e.target.value)}
              >
                <option value="inaccurate_analysis">Inaccurate Tone / Framing Analysis</option>
                <option value="incorrect_grouping">Incorrect Event Grouping</option>
                <option value="duplicate_bug">Missed Duplicate Article</option>
                <option value="general">General Suggestion or Bug</option>
              </select>
            </div>

            <div>
              <label htmlFor="fb-msg" className="form-label">
                Explanation & Evidence
              </label>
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
                      <StatusBadge variant={fb.status === 'resolved' ? 'success' : 'warning'}>
                        {fb.status}
                      </StatusBadge>
                    </div>
                    <p style={{ color: 'var(--color-text-secondary)', fontSize: '0.875rem', margin: '0.5rem 0' }}>
                      {fb.message}
                    </p>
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
    </div>
  )
}

export default UserWorkspace
