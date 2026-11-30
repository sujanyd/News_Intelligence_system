import React, { useState, useEffect } from 'react'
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
        setStatusMsg('Collection created successfully.')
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
        setStatusMsg('Report submitted to editorial/engineering triage.')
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
      <div className="max-w-xl mx-auto my-12 p-8 bg-paper border border-stone-300 text-center font-sans">
        <h2 className="font-serif text-2xl font-bold mb-2">Authentication Required</h2>
        <p className="text-stone-600 mb-6">Please log in to access your personal research workspace.</p>
        <button
          onClick={() => onNavigate('login')}
          className="px-6 py-2 bg-stone-900 text-stone-100 font-serif font-bold uppercase tracking-wider"
        >
          Sign In
        </button>
      </div>
    )
  }

  return (
    <div className="workspace-container max-w-5xl mx-auto py-6 px-4">
      {/* Workspace Header */}
      <div className="border-b-2 border-stone-800 pb-4 mb-6 flex flex-col md:flex-row justify-between items-start md:items-end gap-4">
        <div>
          <span className="font-sans text-xs uppercase tracking-widest text-stone-500">Personal Analyst Workspace</span>
          <h1 className="font-serif text-3xl font-bold text-stone-900">{user?.display_name || 'My Research'}</h1>
          <p className="font-sans text-xs text-stone-600 mt-1">{user?.email} • Role: {user?.role}</p>
        </div>

        {/* Sub-navigation tabs */}
        <div className="flex border border-stone-300 bg-stone-100 p-1 font-sans text-xs font-semibold">
          <button
            onClick={() => setActiveSubTab('bookmarks')}
            className={`px-4 py-1.5 transition-colors ${
              activeSubTab === 'bookmarks' ? 'bg-stone-900 text-stone-100' : 'text-stone-700 hover:text-stone-900'
            }`}
          >
            Bookmarks ({bookmarks.length})
          </button>
          <button
            onClick={() => setActiveSubTab('collections')}
            className={`px-4 py-1.5 transition-colors ${
              activeSubTab === 'collections' ? 'bg-stone-900 text-stone-100' : 'text-stone-700 hover:text-stone-900'
            }`}
          >
            Collections ({collections.length})
          </button>
          <button
            onClick={() => setActiveSubTab('feedback')}
            className={`px-4 py-1.5 transition-colors ${
              activeSubTab === 'feedback' ? 'bg-stone-900 text-stone-100' : 'text-stone-700 hover:text-stone-900'
            }`}
          >
            Feedback & Reports
          </button>
        </div>
      </div>

      {statusMsg && (
        <div className="mb-4 p-3 bg-emerald-50 border border-emerald-300 text-emerald-800 font-sans text-xs">
          {statusMsg}
        </div>
      )}

      {/* Bookmarks Tab */}
      {activeSubTab === 'bookmarks' && (
        <div className="space-y-4">
          {loading ? (
            <p className="font-sans text-stone-500 py-8 text-center">Loading saved bookmarks...</p>
          ) : bookmarks.length === 0 ? (
            <div className="p-8 bg-paper border border-dashed border-stone-300 text-center font-sans">
              <p className="text-stone-600">No bookmarked articles yet.</p>
              <button
                onClick={() => onNavigate('articles')}
                className="mt-3 text-xs uppercase font-bold text-stone-900 underline tracking-wider"
              >
                Browse Articles
              </button>
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {bookmarks.map((bm) => (
                <div key={bm.id} className="p-4 bg-paper border border-stone-300 flex flex-col justify-between">
                  <div>
                    <div className="flex justify-between items-start text-xs text-stone-500 font-sans mb-1">
                      <span>{bm.article_publisher || 'Unknown Publisher'}</span>
                      <span>{new Date(bm.created_at).toLocaleDateString()}</span>
                    </div>
                    <h3 className="font-serif font-bold text-stone-900 text-base leading-snug mb-2">
                      {bm.article_title || `Article #${bm.article_id}`}
                    </h3>
                  </div>
                  <div className="flex justify-between items-center pt-3 border-t border-stone-200 mt-2 text-xs font-sans">
                    <button
                      onClick={() => onNavigate('articles', { articleId: bm.article_id })}
                      className="text-stone-900 font-bold hover:underline"
                    >
                      View Intelligence →
                    </button>
                    <button
                      onClick={() => handleRemoveBookmark(bm.article_id)}
                      className="text-red-600 hover:text-red-800"
                    >
                      Remove
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Collections Tab */}
      {activeSubTab === 'collections' && (
        <div className="space-y-6">
          <form onSubmit={handleCreateCollection} className="p-4 bg-stone-100 border border-stone-300 flex gap-3">
            <input
              type="text"
              required
              placeholder="New Collection Name (e.g., Geopolitical Defense 2026)"
              value={newCollectionName}
              onChange={(e) => setNewCollectionName(e.target.value)}
              className="flex-1 px-3 py-1.5 bg-paper border border-stone-300 font-sans text-xs focus:outline-none"
            />
            <button
              type="submit"
              className="px-4 py-1.5 bg-stone-900 text-stone-100 font-serif text-xs font-bold uppercase tracking-wider"
            >
              Create Folder
            </button>
          </form>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            {collections.map((col) => (
              <div key={col.id} className="p-4 bg-paper border border-stone-300 shadow-sm">
                <span className="font-sans text-[10px] uppercase tracking-widest text-stone-500">
                  {col.article_count} Articles
                </span>
                <h3 className="font-serif font-bold text-lg text-stone-900 mt-1 mb-2">{col.name}</h3>
                <p className="font-sans text-xs text-stone-600 line-clamp-2 mb-4">
                  {col.description || 'No description provided.'}
                </p>
                <div className="text-xs font-sans text-stone-500 border-t border-stone-200 pt-2">
                  Created {new Date(col.created_at).toLocaleDateString()}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Feedback Tab */}
      {activeSubTab === 'feedback' && (
        <div className="space-y-6">
          <form onSubmit={handleSubmitFeedback} className="p-6 bg-paper border border-stone-300 space-y-4">
            <h3 className="font-serif font-bold text-lg text-stone-900 border-b border-stone-200 pb-2">
              Submit Intelligence Feedback or Discrepancy
            </h3>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div>
                <label className="block text-xs uppercase font-sans font-semibold text-stone-700 mb-1">
                  Category
                </label>
                <select
                  value={feedbackCategory}
                  onChange={(e) => setFeedbackCategory(e.target.value)}
                  className="w-full px-3 py-1.5 bg-stone-50 border border-stone-300 font-sans text-xs"
                >
                  <option value="inaccurate_analysis">Inaccurate Framing / Leaning</option>
                  <option value="incorrect_grouping">Incorrect Event Grouping</option>
                  <option value="duplicate_bug">Duplicate Article Missed</option>
                  <option value="general">General Suggestion / Bug</option>
                </select>
              </div>
            </div>

            <div>
              <label className="block text-xs uppercase font-sans font-semibold text-stone-700 mb-1">
                Details & Evidence
              </label>
              <textarea
                required
                rows={3}
                value={newFeedbackMessage}
                onChange={(e) => setNewFeedbackMessage(e.target.value)}
                placeholder="Describe the discrepancy, affected article or event..."
                className="w-full px-3 py-2 bg-stone-50 border border-stone-300 font-sans text-xs focus:outline-none"
              />
            </div>

            <button
              type="submit"
              className="px-6 py-2 bg-stone-900 text-stone-100 font-serif text-xs font-bold uppercase tracking-wider"
            >
              Submit Report
            </button>
          </form>

          <div className="space-y-3">
            <h4 className="font-serif font-bold text-stone-900 text-sm uppercase tracking-wider">
              Previous Submissions
            </h4>
            {feedbackList.map((fb) => (
              <div key={fb.id} className="p-4 bg-paper border border-stone-300 font-sans text-xs">
                <div className="flex justify-between items-center mb-1">
                  <span className="font-bold uppercase tracking-wider text-stone-800">
                    {fb.category.replace('_', ' ')}
                  </span>
                  <span
                    className={`px-2 py-0.5 text-[10px] uppercase font-bold ${
                      fb.status === 'resolved'
                        ? 'bg-emerald-100 text-emerald-800'
                        : 'bg-amber-100 text-amber-800'
                    }`}
                  >
                    {fb.status}
                  </span>
                </div>
                <p className="text-stone-700 mt-1">{fb.message}</p>
                {fb.resolution_notes && (
                  <div className="mt-2 p-2 bg-stone-100 border-l-2 border-stone-800 text-stone-800 text-[11px]">
                    <strong>Admin Resolution:</strong> {fb.resolution_notes}
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}

export default UserWorkspace
