import React, { useState, useEffect } from 'react'
import PageHeader from '../components/PageHeader'
import Card from '../components/Card'
import StatusBadge from '../components/StatusBadge'
import MetricCard from '../components/MetricCard'
import DataTable from '../components/DataTable'
import LoadingState from '../components/LoadingState'
import EmptyState from '../components/EmptyState'
import AlertMessage from '../components/AlertMessage'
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
      const res = await authFetch(
        `/api/v1/admin/feedback/${feedbackId}/resolve?resolution=${encodeURIComponent(notes)}`,
        { method: 'PUT' }
      )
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
      <div style={{ maxWidth: '480px', margin: '3rem auto' }}>
        <Card title="Restricted Area" subtitle="Administrator privileges required">
          <p style={{ color: 'var(--color-text-secondary)', marginBottom: '1.25rem' }}>
            Please authenticate using an administrative account to access system controls.
          </p>
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => onNavigate('login')}
          >
            Sign In as Admin
          </button>
        </Card>
      </div>
    )
  }

  const userColumns = [
    {
      key: 'user',
      label: 'Analyst / Email',
      render: (u) => (
        <div>
          <strong style={{ color: 'var(--color-text-primary)' }}>{u.display_name}</strong>
          <div style={{ fontSize: '0.75rem', color: 'var(--color-text-muted)' }}>{u.email}</div>
        </div>
      ),
    },
    {
      key: 'role',
      label: 'Role',
      render: (u) => (
        <StatusBadge variant={u.role === 'ADMIN' ? 'accent' : 'neutral'}>
          {u.role}
        </StatusBadge>
      ),
    },
    {
      key: 'provider',
      label: 'Auth Method',
      render: (u) => (
        <span style={{ fontSize: '0.75rem', textTransform: 'uppercase', fontWeight: 600, color: u.auth_provider === 'google' ? 'var(--color-primary)' : 'var(--color-text-secondary)' }}>
          {u.auth_provider === 'google' ? 'Google OAuth' : 'Email/Password'}
        </span>
      ),
    },
    {
      key: 'status',
      label: 'Account Status',
      render: (u) => (
        <StatusBadge variant={u.account_status === 'active' ? 'success' : 'danger'}>
          {u.account_status}
        </StatusBadge>
      ),
    },
    {
      key: 'created_at',
      label: 'Registered Date',
      render: (u) => (
        <span style={{ fontSize: '0.8125rem', color: 'var(--color-text-secondary)' }}>
          {new Date(u.created_at).toLocaleDateString()}
        </span>
      ),
    },
    {
      key: 'actions',
      label: 'Actions',
      render: (u) => (
        u.id !== user.id ? (
          <button
            type="button"
            className={`btn btn-sm ${u.account_status === 'active' ? 'btn-secondary' : 'btn-primary'}`}
            onClick={() => handleToggleUserStatus(u)}
          >
            {u.account_status === 'active' ? 'Suspend' : 'Activate'}
          </button>
        ) : (
          <span style={{ fontSize: '0.75rem', color: 'var(--color-text-muted)' }}>Self</span>
        )
      ),
    },
  ]

  const auditColumns = [
    {
      key: 'action',
      label: 'Action',
      render: (log) => (
        <div>
          <strong style={{ color: 'var(--color-primary)' }}>{log.action}</strong>
          <div style={{ fontSize: '0.75rem', color: 'var(--color-text-muted)' }}>
            Target: {log.resource_type} {log.resource_id ? `#${log.resource_id}` : ''}
          </div>
        </div>
      ),
    },
    {
      key: 'summary',
      label: 'Details',
      render: (log) => (
        <span style={{ fontSize: '0.8125rem', color: 'var(--color-text-secondary)' }}>
          {log.sanitized_change_summary}
        </span>
      ),
    },
    {
      key: 'ip_address',
      label: 'IP / Origin',
      render: (log) => (
        <span style={{ fontSize: '0.75rem', fontFamily: 'var(--font-family-mono)' }}>
          {log.ip_address || 'Local/Internal'}
        </span>
      ),
    },
    {
      key: 'created_at',
      label: 'Timestamp',
      render: (log) => (
        <span style={{ fontSize: '0.75rem', color: 'var(--color-text-muted)' }}>
          {new Date(log.created_at).toLocaleString()}
        </span>
      ),
    },
  ]

  return (
    <div className="admin-page" style={{ display: 'flex', flexDirection: 'column', gap: '1.5rem' }}>
      <PageHeader
        title="Administration Portal"
        description="Core platform telemetry, user account controls, and security audit ledger."
        badge={<StatusBadge variant="accent">Admin Privileges Active</StatusBadge>}
        action={
          <div style={{ display: 'flex', gap: '0.5rem' }}>
            <button
              type="button"
              className={`btn ${activeTab === 'overview' ? 'btn-primary' : 'btn-secondary'}`}
              onClick={() => setActiveTab('overview')}
            >
              System Metrics
            </button>
            <button
              type="button"
              className={`btn ${activeTab === 'users' ? 'btn-primary' : 'btn-secondary'}`}
              onClick={() => setActiveTab('users')}
            >
              Users ({users.length || stats?.total_users || 0})
            </button>
            <button
              type="button"
              className={`btn ${activeTab === 'logs' ? 'btn-primary' : 'btn-secondary'}`}
              onClick={() => setActiveTab('logs')}
            >
              Audit Logs
            </button>
            <button
              type="button"
              className={`btn ${activeTab === 'feedback' ? 'btn-primary' : 'btn-secondary'}`}
              onClick={() => setActiveTab('feedback')}
            >
              Feedback Triage
            </button>
          </div>
        }
      />

      {statusMessage && (
        <AlertMessage type="info" message={statusMessage} />
      )}

      {loading && <LoadingState message="Loading administrative data…" />}

      {/* Overview Tab */}
      {activeTab === 'overview' && !loading && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '1.5rem' }}>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '1rem' }}>
            <MetricCard
              title="Registered Users"
              value={stats?.total_users ?? 0}
              description={`${stats?.active_users ?? 0} active analyst accounts`}
              status="accent"
              icon="👤"
            />
            <MetricCard
              title="Indexed Articles"
              value={stats?.total_articles ?? 0}
              description="PostgreSQL records & Qdrant vectors"
              status="primary"
              icon="📰"
            />
            <MetricCard
              title="Grouped Events"
              value={stats?.total_events ?? 0}
              description="Multi-publisher story clusters"
              status="info"
              icon="🗂️"
            />
            <MetricCard
              title="Active Sources"
              value={stats?.total_sources ?? 0}
              description="Automated RSS ingest feeds"
              status="success"
              icon="📡"
            />
          </div>

          <Card title="Operational Configuration" subtitle="Runtime infrastructure status">
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(280px, 1fr))', gap: '1rem', fontSize: '0.875rem' }}>
              <div style={{ padding: '1rem', border: '1px solid var(--color-border)', borderRadius: 'var(--radius-md)' }}>
                <strong>PostgreSQL Database</strong>
                <p style={{ color: 'var(--color-text-secondary)', marginTop: '0.25rem' }}>
                  Connected on port 5432. All 36 relational tables and constraints active.
                </p>
              </div>
              <div style={{ padding: '1rem', border: '1px solid var(--color-border)', borderRadius: 'var(--radius-md)' }}>
                <strong>Persistent Qdrant Vector Engine</strong>
                <p style={{ color: 'var(--color-text-secondary)', marginTop: '0.25rem' }}>
                  384-dimensional semantic embeddings stored in persistent collection.
                </p>
              </div>
              <div style={{ padding: '1rem', border: '1px solid var(--color-border)', borderRadius: 'var(--radius-md)' }}>
                <strong>Background RSS Scheduler</strong>
                <p style={{ color: 'var(--color-text-secondary)', marginTop: '0.25rem' }}>
                  Active periodic ingestion pipeline configured for publisher feeds.
                </p>
              </div>
            </div>
          </Card>
        </div>
      )}

      {/* Users Tab */}
      {activeTab === 'users' && !loading && (
        <Card title="User Accounts" subtitle="Platform analysts and account permissions">
          {users.length === 0 ? (
            <EmptyState title="No Users Found" message="No user accounts are registered." />
          ) : (
            <DataTable
              caption="List of platform users"
              columns={userColumns}
              rows={users}
            />
          )}
        </Card>
      )}

      {/* Audit Logs Tab */}
      {activeTab === 'logs' && !loading && (
        <Card title="Security Audit Ledger" subtitle="Immutable log of sensitive administrative actions">
          {auditLogs.length === 0 ? (
            <EmptyState title="No Audit Records" message="No administrative changes recorded yet." />
          ) : (
            <DataTable
              caption="Platform administrative audit records"
              columns={auditColumns}
              rows={auditLogs}
            />
          )}
        </Card>
      )}

      {/* Feedback Tab */}
      {activeTab === 'feedback' && !loading && (
        <Card title="Editorial Feedback & Discrepancy Triage" subtitle="User-submitted reports and bias corrections">
          {feedback.length === 0 ? (
            <EmptyState title="Inbox Clean" message="No pending discrepancy reports or user feedback." />
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
              {feedback.map((item) => (
                <div
                  key={item.id}
                  style={{
                    padding: '1rem',
                    border: '1px solid var(--color-border)',
                    borderRadius: 'var(--radius-md)',
                    backgroundColor: 'rgba(var(--surface-tint-rgb), 0.2)',
                  }}
                >
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.5rem' }}>
                    <strong style={{ textTransform: 'capitalize', color: 'var(--color-text-primary)' }}>
                      {item.category.replace('_', ' ')} (Report #{item.id})
                    </strong>
                    <StatusBadge variant={item.status === 'resolved' ? 'success' : 'warning'}>
                      {item.status}
                    </StatusBadge>
                  </div>
                  <p style={{ color: 'var(--color-text-secondary)', margin: '0.5rem 0' }}>{item.message}</p>
                  {item.status !== 'resolved' && (
                    <div style={{ display: 'flex', gap: '0.5rem', marginTop: '0.75rem', paddingTop: '0.75rem', borderTop: '1px solid var(--color-border)' }}>
                      <input
                        type="text"
                        className="form-input"
                        placeholder="Resolution notes…"
                        value={resolveText[item.id] || ''}
                        onChange={(e) => setResolveText({ ...resolveText, [item.id]: e.target.value })}
                        style={{ flex: 1 }}
                      />
                      <button
                        type="button"
                        className="btn btn-primary btn-sm"
                        onClick={() => handleResolveFeedback(item.id)}
                      >
                        Resolve
                      </button>
                    </div>
                  )}
                  {item.resolution_notes && (
                    <div style={{ marginTop: '0.5rem', fontSize: '0.75rem', color: 'var(--color-success)' }}>
                      <strong>Resolution:</strong> {item.resolution_notes}
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </Card>
      )}
    </div>
  )
}

export default AdminPortal
