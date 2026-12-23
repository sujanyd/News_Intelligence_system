import React, { useState, useEffect, useCallback, lazy, Suspense } from 'react'
import PageHeader from '../components/PageHeader'
import Card from '../components/Card'
import StatusBadge from '../components/StatusBadge'
import MetricCard from '../components/MetricCard'
import DataTable from '../components/DataTable'
import LoadingState from '../components/LoadingState'
import EmptyState from '../components/EmptyState'
import AlertMessage from '../components/AlertMessage'
import { useAuth } from '../context/AuthContext'

// Admin-only code: downloaded only when an admin opens Error Monitoring,
// so ordinary visitors do not load it
const ErrorMonitoringPanel = lazy(() => import('../components/errorMonitoring/ErrorMonitoringPanel'))

export function AdminPortal({ onNavigate }) {
  const { user, authFetch, isAdmin, isAuthenticated } = useAuth()
  const [activeTab, setActiveTab] = useState('overview')
  const [stats, setStats] = useState(null)
  const [users, setUsers] = useState([])
  const [userSearch, setUserSearch] = useState('')
  const [auditLogs, setAuditLogs] = useState([])
  const [feedback, setFeedback] = useState([])
  const [jobs, setJobs] = useState([])
  const [settingsList, setSettingsList] = useState([])
  const [aiUsage, setAiUsage] = useState(null)

  const [loading, setLoading] = useState(false)
  const [runningIngestion, setRunningIngestion] = useState(false)
  const [statusMessage, setStatusMessage] = useState(null)
  const [errorMessage, setErrorMessage] = useState(null)
  const [resolveText, setResolveText] = useState({})
  const [newSettingKey, setNewSettingKey] = useState('')
  const [newSettingVal, setNewSettingVal] = useState('')

  const loadStats = useCallback(async () => {
    setLoading(true)
    setErrorMessage(null)
    try {
      const res = await authFetch('/api/v1/admin/overview')
      if (!res.ok) throw new Error('Unable to load live platform telemetry.')
      setStats(await res.json())
    } catch (e) {
      setErrorMessage(e.message)
    } finally {
      setLoading(false)
    }
  }, [authFetch])

  const loadUsers = useCallback(async (query = '') => {
    setLoading(true)
    setErrorMessage(null)
    try {
      const qs = query.trim() ? `?search=${encodeURIComponent(query.trim())}` : ''
      const res = await authFetch(`/api/v1/admin/users${qs}`)
      if (!res.ok) throw new Error('Unable to load registered users.')
      setUsers(await res.json())
    } catch (e) {
      setErrorMessage(e.message)
    } finally {
      setLoading(false)
    }
  }, [authFetch])

  const loadAuditLogs = useCallback(async () => {
    setLoading(true)
    setErrorMessage(null)
    try {
      const res = await authFetch('/api/v1/admin/audit-logs')
      if (!res.ok) throw new Error('Unable to load audit logs.')
      setAuditLogs(await res.json())
    } catch (e) {
      setErrorMessage(e.message)
    } finally {
      setLoading(false)
    }
  }, [authFetch])

  const loadFeedback = useCallback(async () => {
    setLoading(true)
    setErrorMessage(null)
    try {
      const res = await authFetch('/api/v1/admin/feedback')
      if (!res.ok) throw new Error('Unable to load feedback inbox.')
      setFeedback(await res.json())
    } catch (e) {
      setErrorMessage(e.message)
    } finally {
      setLoading(false)
    }
  }, [authFetch])

  const loadJobs = useCallback(async () => {
    setLoading(true)
    setErrorMessage(null)
    try {
      const res = await authFetch('/api/v1/admin/ingestion/jobs')
      if (!res.ok) throw new Error('Unable to load ingestion job history.')
      setJobs(await res.json())
    } catch (e) {
      setErrorMessage(e.message)
    } finally {
      setLoading(false)
    }
  }, [authFetch])

  const loadSettingsAndAi = useCallback(async () => {
    setLoading(true)
    setErrorMessage(null)
    try {
      const [sRes, aRes] = await Promise.all([
        authFetch('/api/v1/admin/settings'),
        authFetch('/api/v1/admin/ai-usage'),
      ])
      if (sRes.ok) setSettingsList(await sRes.json())
      if (aRes.ok) setAiUsage(await aRes.json())
    } catch (e) {
      setErrorMessage(e.message)
    } finally {
      setLoading(false)
    }
  }, [authFetch])

  useEffect(() => {
    if (!isAuthenticated || !isAdmin) return
    if (activeTab === 'overview') loadStats()
    else if (activeTab === 'users') loadUsers(userSearch)
    else if (activeTab === 'jobs') loadJobs()
    else if (activeTab === 'settings') loadSettingsAndAi()
    else if (activeTab === 'logs') loadAuditLogs()
    else if (activeTab === 'feedback') loadFeedback()
  }, [activeTab, isAuthenticated, isAdmin, loadStats, loadUsers, loadJobs, loadSettingsAndAi, loadAuditLogs, loadFeedback, userSearch])

  const handleToggleUserStatus = async (targetUser) => {
    const newStatus = targetUser.account_status === 'active' ? 'suspended' : 'active'
    if (!window.confirm(`Are you sure you want to set ${targetUser.email} to ${newStatus}?`)) return
    setErrorMessage(null)
    try {
      const res = await authFetch(`/api/v1/admin/users/${targetUser.id}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ account_status: newStatus }),
      })
      const data = await res.json().catch(() => ({}))
      if (!res.ok) throw new Error(data.detail || 'Failed to update status.')
      setStatusMessage(`User ${targetUser.email} status updated to ${newStatus}.`)
      loadUsers(userSearch)
    } catch (e) {
      setErrorMessage(e.message)
    }
  }

  const handleToggleUserRole = async (targetUser) => {
    const newRole = targetUser.role === 'ADMIN' ? 'USER' : 'ADMIN'
    if (!window.confirm(`Change role for ${targetUser.email} from ${targetUser.role} to ${newRole}?`)) return
    setErrorMessage(null)
    try {
      const res = await authFetch(`/api/v1/admin/users/${targetUser.id}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ role: newRole }),
      })
      const data = await res.json().catch(() => ({}))
      if (!res.ok) throw new Error(data.detail || 'Failed to update role.')
      setStatusMessage(`User ${targetUser.email} role updated to ${newRole}.`)
      loadUsers(userSearch)
    } catch (e) {
      setErrorMessage(e.message)
    }
  }

  const handleRevokeSessions = async (targetUser) => {
    if (!window.confirm(`Revoke all active login sessions for ${targetUser.email}?`)) return
    setErrorMessage(null)
    try {
      const res = await authFetch(`/api/v1/admin/users/${targetUser.id}/revoke-sessions`, {
        method: 'POST',
      })
      const data = await res.json().catch(() => ({}))
      if (!res.ok) throw new Error(data.detail || 'Failed to revoke sessions.')
      setStatusMessage(data.message || 'Sessions revoked.')
    } catch (e) {
      setErrorMessage(e.message)
    }
  }

  const handleManualIngestion = async () => {
    setRunningIngestion(true)
    setErrorMessage(null)
    try {
      const res = await authFetch('/api/v1/admin/ingestion/run', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({}),
      })
      const data = await res.json().catch(() => ({}))
      if (!res.ok) throw new Error(data.detail || 'Manual ingestion failed.')
      setStatusMessage(
        `Ingestion complete: ${data.feeds_successful}/${data.feeds_attempted} feeds succeeded, ${data.articles_inserted} new articles stored.`
      )
      loadJobs()
    } catch (e) {
      setErrorMessage(e.message)
    } finally {
      setRunningIngestion(false)
    }
  }

  const handleSaveSetting = async (e) => {
    e.preventDefault()
    if (!newSettingKey.trim()) return
    setErrorMessage(null)
    try {
      const res = await authFetch(`/api/v1/admin/settings/${encodeURIComponent(newSettingKey.trim())}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ setting_value: newSettingVal }),
      })
      if (!res.ok) throw new Error('Failed to save setting.')
      setNewSettingKey('')
      setNewSettingVal('')
      setStatusMessage('System setting saved and audited.')
      loadSettingsAndAi()
    } catch (e) {
      setErrorMessage(e.message)
    }
  }

  const handleResolveFeedback = async (feedbackId) => {
    const notes = resolveText[feedbackId] || 'Acknowledged and addressed.'
    setErrorMessage(null)
    try {
      const res = await authFetch(
        `/api/v1/admin/feedback/${feedbackId}/resolve?resolution=${encodeURIComponent(notes)}`,
        { method: 'PUT' }
      )
      if (!res.ok) throw new Error('Failed to resolve feedback.')
      setStatusMessage(`Feedback #${feedbackId} marked as resolved.`)
      loadFeedback()
    } catch (e) {
      setErrorMessage(e.message)
    }
  }

  if (!isAuthenticated || !isAdmin) {
    return (
      <div style={{ maxWidth: '480px', margin: '3rem auto' }}>
        <Card title="Restricted Area" subtitle="Administrator privileges required">
          <p style={{ color: 'var(--color-text-secondary)', marginBottom: '1.25rem' }}>
            Please authenticate using an administrative account to access system controls.
          </p>
          <button type="button" className="btn btn-primary" onClick={() => onNavigate('login')}>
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
        <StatusBadge variant={u.role === 'ADMIN' ? 'accent' : 'neutral'}>{u.role}</StatusBadge>
      ),
    },
    {
      key: 'provider',
      label: 'Auth / MFA',
      render: (u) => (
        <span style={{ fontSize: '0.75rem', color: 'var(--color-text-secondary)' }}>
          {(u.auth_provider || 'local').toUpperCase()} · {u.mfa_enabled ? 'MFA On' : 'MFA Off'}
        </span>
      ),
    },
    {
      key: 'status',
      label: 'Status',
      render: (u) => (
        <StatusBadge variant={u.account_status === 'active' ? 'success' : 'danger'}>
          {u.account_status}
        </StatusBadge>
      ),
    },
    {
      key: 'actions',
      label: 'Actions',
      render: (u) => (
        u.id !== user.id ? (
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.35rem' }}>
            <button
              type="button"
              className={`btn btn-sm ${u.account_status === 'active' ? 'btn-secondary' : 'btn-primary'}`}
              onClick={() => handleToggleUserStatus(u)}
            >
              {u.account_status === 'active' ? 'Suspend' : 'Activate'}
            </button>
            <button
              type="button"
              className="btn btn-sm btn-secondary"
              onClick={() => handleToggleUserRole(u)}
            >
              {u.role === 'ADMIN' ? 'Demote' : 'Make Admin'}
            </button>
            <button
              type="button"
              className="btn btn-sm btn-ghost"
              onClick={() => handleRevokeSessions(u)}
            >
              Revoke Sessions
            </button>
          </div>
        ) : (
          <span style={{ fontSize: '0.75rem', color: 'var(--color-text-muted)' }}>Self</span>
        )
      ),
    },
  ]

  const jobColumns = [
    { key: 'id', label: 'Run ID', render: (j) => `#${j.id}` },
    { key: 'source', label: 'Source', render: (j) => j.source_name || 'Global / Batch' },
    {
      key: 'status',
      label: 'Status',
      render: (j) => (
        <StatusBadge variant={j.job_status === 'completed' ? 'success' : 'danger'}>
          {j.job_status}
        </StatusBadge>
      ),
    },
    {
      key: 'counts',
      label: 'Collected / Skipped',
      render: (j) => `${j.articles_collected} new · ${j.duplicates_skipped} skipped`,
    },
    {
      key: 'started_at',
      label: 'Timestamp',
      render: (j) => new Date(j.started_at).toLocaleString(),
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
      label: 'IP / Request ID',
      render: (log) => (
        <span style={{ fontSize: '0.75rem', fontFamily: 'var(--font-family-mono)' }}>
          {log.ip_address || 'internal'}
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
        description="Live platform telemetry, user & session governance, RSS ingestion jobs, AI quotas, error monitoring, and immutable security audit ledger."
        badge={<StatusBadge variant="accent">Admin Privileges Active</StatusBadge>}
        action={
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.5rem' }}>
            <button type="button" className={`btn ${activeTab === 'overview' ? 'btn-primary' : 'btn-secondary'}`} onClick={() => setActiveTab('overview')}>
              System Metrics
            </button>
            <button type="button" className={`btn ${activeTab === 'users' ? 'btn-primary' : 'btn-secondary'}`} onClick={() => setActiveTab('users')}>
              Users ({stats?.total_users ?? users.length})
            </button>
            <button type="button" className={`btn ${activeTab === 'jobs' ? 'btn-primary' : 'btn-secondary'}`} onClick={() => setActiveTab('jobs')}>
              Ingestion Jobs
            </button>
            <button type="button" className={`btn ${activeTab === 'settings' ? 'btn-primary' : 'btn-secondary'}`} onClick={() => setActiveTab('settings')}>
              Settings &amp; AI Quotas
            </button>
            <button type="button" className={`btn ${activeTab === 'logs' ? 'btn-primary' : 'btn-secondary'}`} onClick={() => setActiveTab('logs')}>
              Audit Logs
            </button>
            <button type="button" className={`btn ${activeTab === 'feedback' ? 'btn-primary' : 'btn-secondary'}`} onClick={() => setActiveTab('feedback')}>
              Feedback ({stats?.pending_feedback_count ?? 0})
            </button>
            <button type="button" className={`btn ${activeTab === 'errors' ? 'btn-primary' : 'btn-secondary'}`} onClick={() => setActiveTab('errors')}>
              Error Monitoring
            </button>
          </div>
        }
      />

      {statusMessage && <AlertMessage type="info" message={statusMessage} />}
      {errorMessage && <AlertMessage type="error" title="Admin Error:" message={errorMessage} />}
      {loading && <LoadingState message="Loading live administrative telemetry…" />}

      {/* Overview Tab — 100% live database & infrastructure metrics */}
      {activeTab === 'overview' && !loading && stats && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '1.5rem' }}>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '1rem' }}>
            <MetricCard
              title="Registered Users"
              value={stats.total_users}
              description={`${stats.active_users} active · ${stats.suspended_users} suspended`}
              status="accent"
              icon="👤"
            />
            <MetricCard
              title="Indexed Articles"
              value={stats.total_articles}
              description={`${stats.qdrant_vector_count} vectors in Qdrant`}
              status="primary"
              icon="📰"
            />
            <MetricCard
              title="Grouped Events"
              value={stats.total_events}
              description={`${stats.total_sources} registered sources`}
              status="info"
              icon="🗂️"
            />
            <MetricCard
              title="Ingestion Jobs (24h)"
              value={stats.ingestion_jobs_24h}
              description={`${stats.failed_jobs_24h} failed · ${stats.ai_requests_24h} AI ops`}
              status={stats.failed_jobs_24h > 0 ? 'warning' : 'success'}
              icon="📡"
            />
          </div>

          <Card title="Live Runtime Infrastructure" subtitle="Probed directly from backend services (no hardcoded values)">
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))', gap: '1rem', fontSize: '0.875rem' }}>
              <div style={{ padding: '1rem', border: '1px solid var(--color-border)', borderRadius: 'var(--radius-md)' }}>
                <strong>Primary Database ({stats.database_dialect})</strong>
                <p style={{ color: 'var(--color-text-secondary)', marginTop: '0.25rem' }}>
                  Status: {stats.database_status} · {stats.database_table_count} active tables.
                </p>
              </div>
              <div style={{ padding: '1rem', border: '1px solid var(--color-border)', borderRadius: 'var(--radius-md)' }}>
                <strong>Qdrant Vector Engine</strong>
                <p style={{ color: 'var(--color-text-secondary)', marginTop: '0.25rem' }}>
                  Status: {stats.qdrant_status} · {stats.qdrant_vector_count} vectors ({stats.embedding_provider}, {stats.embedding_dimensions}d).
                </p>
              </div>
              <div style={{ padding: '1rem', border: '1px solid var(--color-border)', borderRadius: 'var(--radius-md)' }}>
                <strong>RSS Scheduler &amp; Auth Providers</strong>
                <p style={{ color: 'var(--color-text-secondary)', marginTop: '0.25rem' }}>
                  Scheduler: {stats.scheduler_running ? `running (every ${stats.scheduler_interval_minutes}m)` : 'stopped'} · Google OAuth: {stats.google_oauth_enabled ? 'enabled' : 'disabled'} · Email: {stats.email_delivery_configured ? 'configured' : 'unconfigured'}.
                </p>
              </div>
            </div>
          </Card>
        </div>
      )}

      {/* Users Tab */}
      {activeTab === 'users' && !loading && (
        <Card title="User Accounts" subtitle="Search users, manage roles, suspend accounts, or revoke active sessions">
          <div style={{ marginBottom: '1rem', maxWidth: '400px' }}>
            <input
              type="search"
              className="form-input"
              aria-label="Search users by email or name"
              placeholder="Search by email or display name…"
              value={userSearch}
              onChange={(e) => setUserSearch(e.target.value)}
            />
          </div>
          {users.length === 0 ? (
            <EmptyState title="No Users Found" message="No user accounts match the current search filter." />
          ) : (
            <DataTable caption="List of platform users" columns={userColumns} rows={users} />
          )}
        </Card>
      )}

      {/* Ingestion Jobs Tab */}
      {activeTab === 'jobs' && !loading && (
        <Card
          title="RSS Ingestion Jobs"
          subtitle="Persistent execution log across manual and scheduled collection runs"
          action={
            <button
              type="button"
              className="btn btn-primary btn-sm"
              disabled={runningIngestion}
              onClick={handleManualIngestion}
            >
              {runningIngestion ? 'Collecting Feeds…' : 'Trigger Manual Ingestion'}
            </button>
          }
        >
          {jobs.length === 0 ? (
            <EmptyState title="No Ingestion Runs Recorded" message="Trigger an RSS ingestion run above to populate job history." />
          ) : (
            <DataTable caption="Ingestion job execution history" columns={jobColumns} rows={jobs} />
          )}
        </Card>
      )}

      {/* Settings & AI Usage Tab */}
      {activeTab === 'settings' && !loading && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '1.5rem' }}>
          {aiUsage && (
            <Card title="AI Usage &amp; Cost Safeguards" subtitle="Daily quota enforcement across embedding and analysis operations">
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: '1rem' }}>
                <MetricCard title="AI Requests Today" value={aiUsage.requests_today} description={`Global daily cap: ${aiUsage.daily_global_quota}`} status="info" />
                <MetricCard title="Per-User Daily Quota" value={aiUsage.daily_user_quota} description="Max AI ops per user per day" status="accent" />
                <MetricCard title="Estimated Cost Today" value={`$${aiUsage.estimated_cost_today.toFixed(4)}`} description="Tracked from ai_usage_logs" status="success" />
              </div>
            </Card>
          )}

          <Card title="Runtime System Settings" subtitle="All changes are recorded in the immutable admin audit ledger">
            <form onSubmit={handleSaveSetting} style={{ display: 'flex', flexWrap: 'wrap', gap: '0.75rem', marginBottom: '1.25rem' }}>
              <input
                type="text"
                className="form-input"
                aria-label="Setting Key"
                placeholder="Setting key (e.g. maintenance_mode)"
                value={newSettingKey}
                onChange={(e) => setNewSettingKey(e.target.value)}
                required
              />
              <input
                type="text"
                className="form-input"
                aria-label="Setting Value"
                placeholder="Value (e.g. false)"
                value={newSettingVal}
                onChange={(e) => setNewSettingVal(e.target.value)}
                required
              />
              <button type="submit" className="btn btn-primary btn-sm">Save Setting</button>
            </form>

            {settingsList.length === 0 ? (
              <EmptyState title="No Custom Settings" message="Add a runtime setting key/value above." />
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', gap: '0.5rem' }}>
                {settingsList.map((s) => (
                  <div key={s.id} style={{ display: 'flex', justifyContent: 'space-between', padding: '0.75rem', border: '1px solid var(--color-border)', borderRadius: 'var(--radius-sm)' }}>
                    <strong>{s.setting_key}</strong>
                    <span style={{ fontFamily: 'var(--font-family-mono)', fontSize: '0.8125rem' }}>{s.setting_value}</span>
                  </div>
                ))}
              </div>
            )}
          </Card>
        </div>
      )}

      {/* Audit Logs Tab */}
      {activeTab === 'logs' && !loading && (
        <Card title="Security Audit Ledger" subtitle="Immutable log of sensitive administrative actions">
          {auditLogs.length === 0 ? (
            <EmptyState title="No Audit Records" message="No administrative changes recorded yet." />
          ) : (
            <DataTable caption="Platform administrative audit records" columns={auditColumns} rows={auditLogs} />
          )}
        </Card>
      )}

      {/* Error Monitoring Tab — live data from /api/v1/admin/errors (ADMIN + verified MFA) */}
      {activeTab === 'errors' && (
        <Suspense fallback={<LoadingState message="Opening error monitoring…" />}>
          <ErrorMonitoringPanel authFetch={authFetch} onSignIn={() => onNavigate('login')} />
        </Suspense>
      )}

      {/* Feedback Tab */}
      {activeTab === 'feedback' && !loading && (
        <Card title="Editorial Feedback &amp; Discrepancy Triage" subtitle="User-submitted reports, bias corrections, and removal requests">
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
                    <StatusBadge variant={item.status === 'resolved' ? 'success' : 'warning'}>{item.status}</StatusBadge>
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
                      <button type="button" className="btn btn-primary btn-sm" onClick={() => handleResolveFeedback(item.id)}>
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
