import React, { useState, useEffect } from 'react'
import { useAuth } from '../context/AuthContext'

export function AdminPortal({ onNavigate }) {
  const { user, authFetch, isAdmin, isAuthenticated } = useAuth()
  const [activeTab, setActiveTab] = useState('overview')
  const [stats, setStats] = useState(null)
  const [users, setUsers] = useState([])
  const [auditLogs, setAuditLogs] = useState([])
  const [feedback, setFeedback] = useState([])
  const [loading, setLoading] = useState(false)
  const [statusMessage, setStatusMessage] = useState(null)
  const [resolveText, setResolveText] = useState({})

  useEffect(() => {
    if (!isAuthenticated || !isAdmin) return

    if (activeTab === 'overview') {
      loadStats()
    } else if (activeTab === 'users') {
      loadUsers()
    } else if (activeTab === 'logs') {
      loadAuditLogs()
    } else if (activeTab === 'feedback') {
      loadFeedback()
    }
  }, [activeTab, isAuthenticated, isAdmin])

  const loadStats = async () => {
    setLoading(true)
    try {
      const res = await authFetch('/api/v1/admin/overview')
      if (res.ok) setStats(await res.json())
    } catch (e) {
      console.error(e)
    } finally {
      setLoading(false)
    }
  }

  const loadUsers = async () => {
    setLoading(true)
    try {
      const res = await authFetch('/api/v1/admin/users')
      if (res.ok) setUsers(await res.json())
    } catch (e) {
      console.error(e)
    } finally {
      setLoading(false)
    }
  }

  const loadAuditLogs = async () => {
    setLoading(true)
    try {
      const res = await authFetch('/api/v1/admin/audit-logs')
      if (res.ok) setAuditLogs(await res.json())
    } catch (e) {
      console.error(e)
    } finally {
      setLoading(false)
    }
  }

  const loadFeedback = async () => {
    setLoading(true)
    try {
      const res = await authFetch('/api/v1/admin/feedback')
      if (res.ok) setFeedback(await res.json())
    } catch (e) {
      console.error(e)
    } finally {
      setLoading(false)
    }
  }

  const handleToggleUserStatus = async (targetUser) => {
    const newStatus = targetUser.account_status === 'active' ? 'suspended' : 'active'
    try {
      const res = await authFetch(`/api/v1/admin/users/${targetUser.id}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ account_status: newStatus }),
      })
      if (res.ok) {
        setStatusMessage(`User ${targetUser.email} status updated to ${newStatus}.`)
        loadUsers()
      } else {
        const err = await res.json()
        setStatusMessage(`Error: ${err.detail}`)
      }
    } catch (e) {
      console.error(e)
    }
  }

  const handleResolveFeedback = async (feedbackId) => {
    const notes = resolveText[feedbackId] || 'Acknowledged and addressed.'
    try {
      const res = await authFetch(`/api/v1/admin/feedback/${feedbackId}/resolve?resolution=${encodeURIComponent(notes)}`, {
        method: 'PUT',
      })
      if (res.ok) {
        setStatusMessage(`Feedback #${feedbackId} marked as resolved.`)
        loadFeedback()
      }
    } catch (e) {
      console.error(e)
    }
  }

  if (!isAuthenticated || !isAdmin) {
    return (
      <div className="max-w-xl mx-auto my-12 p-8 bg-paper border border-red-300 text-center font-sans">
        <h2 className="font-serif text-2xl font-bold text-red-900 mb-2">Restricted Access</h2>
        <p className="text-stone-600 mb-6">Administrator credentials are required to view this portal.</p>
        <button
          onClick={() => onNavigate('login')}
          className="px-6 py-2 bg-stone-900 text-stone-100 font-serif font-bold uppercase tracking-wider"
        >
          Sign In as Admin
        </button>
      </div>
    )
  }

  return (
    <div className="admin-portal max-w-6xl mx-auto py-6 px-4">
      {/* Portal Header */}
      <div className="border-b-2 border-stone-800 pb-4 mb-6 flex flex-col md:flex-row justify-between items-start md:items-end gap-4">
        <div>
          <span className="font-sans text-xs uppercase tracking-widest text-stone-500">Parallax Core Platform</span>
          <h1 className="font-serif text-3xl font-bold text-stone-900">Administration Portal</h1>
          <p className="font-sans text-xs text-stone-600 mt-1">Logged in as {user?.email} (ADMIN)</p>
        </div>

        {/* Tab switcher */}
        <div className="flex border border-stone-300 bg-stone-100 p-1 font-sans text-xs font-semibold">
          <button
            onClick={() => setActiveTab('overview')}
            className={`px-4 py-1.5 transition-colors ${
              activeTab === 'overview' ? 'bg-stone-900 text-stone-100' : 'text-stone-700 hover:text-stone-900'
            }`}
          >
            System Metrics
          </button>
          <button
            onClick={() => setActiveTab('users')}
            className={`px-4 py-1.5 transition-colors ${
              activeTab === 'users' ? 'bg-stone-900 text-stone-100' : 'text-stone-700 hover:text-stone-900'
            }`}
          >
            User Controls
          </button>
          <button
            onClick={() => setActiveTab('logs')}
            className={`px-4 py-1.5 transition-colors ${
              activeTab === 'logs' ? 'bg-stone-900 text-stone-100' : 'text-stone-700 hover:text-stone-900'
            }`}
          >
            Audit Logs
          </button>
          <button
            onClick={() => setActiveTab('feedback')}
            className={`px-4 py-1.5 transition-colors ${
              activeTab === 'feedback' ? 'bg-stone-900 text-stone-100' : 'text-stone-700 hover:text-stone-900'
            }`}
          >
            Triage Feedback
          </button>
        </div>
      </div>

      {statusMessage && (
        <div className="mb-4 p-3 bg-stone-100 border border-stone-400 text-stone-900 font-sans text-xs">
          {statusMessage}
        </div>
      )}

      {/* Overview Metrics */}
      {activeTab === 'overview' && (
        <div className="space-y-6">
          <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
            <div className="p-4 bg-paper border border-stone-300">
              <span className="font-sans text-xs uppercase tracking-wider text-stone-500">Total Users</span>
              <div className="font-serif text-3xl font-bold text-stone-900 mt-1">{stats?.total_users ?? '—'}</div>
              <span className="font-sans text-[11px] text-emerald-700 font-semibold">{stats?.active_users ?? 0} active</span>
            </div>
            <div className="p-4 bg-paper border border-stone-300">
              <span className="font-sans text-xs uppercase tracking-wider text-stone-500">Indexed Articles</span>
              <div className="font-serif text-3xl font-bold text-stone-900 mt-1">{stats?.total_articles ?? '—'}</div>
              <span className="font-sans text-[11px] text-stone-600 font-semibold">PostgreSQL & Qdrant</span>
            </div>
            <div className="p-4 bg-paper border border-stone-300">
              <span className="font-sans text-xs uppercase tracking-wider text-stone-500">Grouped Events</span>
              <div className="font-serif text-3xl font-bold text-stone-900 mt-1">{stats?.total_events ?? '—'}</div>
              <span className="font-sans text-[11px] text-stone-600 font-semibold">Cross-Publisher</span>
            </div>
            <div className="p-4 bg-paper border border-stone-300">
              <span className="font-sans text-xs uppercase tracking-wider text-stone-500">Active Sources</span>
              <div className="font-serif text-3xl font-bold text-stone-900 mt-1">{stats?.total_sources ?? '—'}</div>
              <span className="font-sans text-[11px] text-stone-600 font-semibold">RSS Feed Collectors</span>
            </div>
          </div>
        </div>
      )}

      {/* Users Management */}
      {activeTab === 'users' && (
        <div className="bg-paper border border-stone-300 overflow-x-auto">
          <table className="w-full text-left font-sans text-xs">
            <thead className="bg-stone-100 border-b border-stone-300 uppercase tracking-wider text-stone-600">
              <tr>
                <th className="p-3">User</th>
                <th className="p-3">Role</th>
                <th className="p-3">Status</th>
                <th className="p-3">Registered</th>
                <th className="p-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-stone-200">
              {users.map((u) => (
                <tr key={u.id}>
                  <td className="p-3 font-semibold text-stone-900">
                    {u.display_name} <br />
                    <span className="font-normal text-stone-500">{u.email}</span>
                  </td>
                  <td className="p-3">
                    <span className={`px-2 py-0.5 rounded text-[10px] font-bold ${u.role === 'ADMIN' ? 'bg-purple-100 text-purple-800' : 'bg-stone-100 text-stone-800'}`}>
                      {u.role}
                    </span>
                  </td>
                  <td className="p-3">
                    <span className={`px-2 py-0.5 rounded text-[10px] font-bold ${u.account_status === 'active' ? 'bg-emerald-100 text-emerald-800' : 'bg-red-100 text-red-800'}`}>
                      {u.account_status}
                    </span>
                  </td>
                  <td className="p-3 text-stone-500">{new Date(u.created_at).toLocaleDateString()}</td>
                  <td className="p-3 text-right">
                    {u.id !== user.id && (
                      <button
                        onClick={() => handleToggleUserStatus(u)}
                        className={`text-xs font-bold hover:underline ${u.account_status === 'active' ? 'text-red-700' : 'text-emerald-700'}`}
                      >
                        {u.account_status === 'active' ? 'Suspend' : 'Activate'}
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* Audit Logs */}
      {activeTab === 'logs' && (
        <div className="bg-paper border border-stone-300 divide-y divide-stone-200 font-sans text-xs">
          {auditLogs.map((log) => (
            <div key={log.id} className="p-4 flex flex-col md:flex-row justify-between items-start md:items-center gap-2">
              <div>
                <span className="font-bold text-stone-900 uppercase tracking-wide mr-2">[{log.action}]</span>
                <span className="text-stone-700">{log.sanitized_change_summary}</span>
                <div className="text-[11px] text-stone-500 mt-0.5">
                  Target: {log.resource_type} {log.resource_id} • IP: {log.ip_address || 'Internal'}
                </div>
              </div>
              <span className="text-[11px] text-stone-400 whitespace-nowrap">
                {new Date(log.created_at).toLocaleString()}
              </span>
            </div>
          ))}
        </div>
      )}

      {/* Feedback Triage */}
      {activeTab === 'feedback' && (
        <div className="space-y-4">
          {feedback.map((item) => (
            <div key={item.id} className="p-4 bg-paper border border-stone-300 font-sans text-xs">
              <div className="flex justify-between items-center mb-2">
                <span className="font-bold uppercase tracking-wider text-stone-800">
                  {item.category.replace('_', ' ')} (ID: #{item.id})
                </span>
                <span className={`px-2 py-0.5 text-[10px] font-bold ${item.status === 'resolved' ? 'bg-emerald-100 text-emerald-800' : 'bg-amber-100 text-amber-800'}`}>
                  {item.status}
                </span>
              </div>
              <p className="text-stone-800 mb-3">{item.message}</p>
              {item.status !== 'resolved' && (
                <div className="flex gap-2 pt-2 border-t border-stone-200">
                  <input
                    type="text"
                    placeholder="Resolution notes..."
                    value={resolveText[item.id] || ''}
                    onChange={(e) => setResolveText({ ...resolveText, [item.id]: e.target.value })}
                    className="flex-1 px-3 py-1 bg-stone-50 border border-stone-300 text-xs focus:outline-none"
                  />
                  <button
                    onClick={() => handleResolveFeedback(item.id)}
                    className="px-3 py-1 bg-stone-900 text-stone-100 font-serif font-bold text-xs uppercase"
                  >
                    Resolve
                  </button>
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

export default AdminPortal
