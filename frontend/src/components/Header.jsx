import React from 'react'
import { API_BASE_URL_LABEL } from '../api/config'
import StatusBadge from './StatusBadge'
import ThemeToggle from './ThemeToggle'
import { useAuth } from '../context/AuthContext'

/**
 * Top Application Header Component
 * 
 * Displays the site name: "Parallax",
 * active page breadcrumb, light/dark theme button, API status pill, mobile drawer toggle,
 * and user auth status indicator with sign in / sign out controls.
 * 
 * @param {Object} props
 * @param {string} props.activeTab - Currently active tab
 * @param {() => void} props.onToggleMobileMenu - Toggle mobile sidebar drawer
 * @param {() => void} [props.onOpenPalette] - Open the quick jump box (Ctrl+K)
 * @param {(tab: string) => void} [props.onNavigate] - Navigation handler
 */
export function Header({ activeTab, onToggleMobileMenu, onOpenPalette, onNavigate }) {
  const { user, isAuthenticated, logout } = useAuth()

  const getTabLabel = (id) => {
    switch (id) {
      case 'dashboard':
        return 'Dashboard'
      case 'articles':
        return 'Articles'
      case 'stories':
        return 'Stories'
      case 'sources':
        return 'Sources'
      case 'comparisons':
        return 'Comparisons'
      case 'reports':
        return 'Reports'
      case 'workspace':
        return 'My Workspace'
      case 'admin':
        return 'Admin Portal'
      case 'login':
        return 'Sign In'
      case 'register':
        return 'Register'
      default:
        return 'Dashboard'
    }
  }

  return (
    <header className="app-top-header">
      <div className="header-left">
        {/* Mobile menu hamburger toggle */}
        <button
          type="button"
          className="mobile-hamburger-btn"
          onClick={onToggleMobileMenu}
          aria-label="Toggle navigation menu"
        >
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <path d="M4 12h16M4 6h16M4 18h16" />
          </svg>
        </button>

        {/* Project Brand & Breadcrumb */}
        <div className="header-title-section">
          <h2 className="header-project-title">Parallax</h2>
          <div className="header-breadcrumb">
            <span className="crumb-root">Platform</span>
            <span className="crumb-separator">/</span>
            <span className="crumb-active">{getTabLabel(activeTab)}</span>
          </div>
        </div>
      </div>

      <div className="header-right">
        {onOpenPalette && (
          <button
            type="button"
            className="btn btn-secondary palette-trigger"
            onClick={onOpenPalette}
            aria-label="Jump to a page (Ctrl+K)"
          >
            <span aria-hidden="true">⌕</span>
            <span className="palette-trigger-text">Jump to…</span>
            <kbd className="palette-kbd">Ctrl K</kbd>
          </button>
        )}
        <ThemeToggle />
        <StatusBadge variant="info" className="header-api-badge">
          API: {API_BASE_URL_LABEL}
        </StatusBadge>

        {/* Authentication status widget */}
        <div className="header-auth-section flex items-center gap-2 pl-2 border-l border-stone-300">
          {isAuthenticated ? (
            <div className="flex items-center gap-2 text-xs font-sans">
              <span className="font-semibold text-stone-800">{user?.display_name || user?.email}</span>
              <button
                type="button"
                onClick={logout}
                className="text-stone-500 hover:text-stone-900 underline"
              >
                Sign out
              </button>
            </div>
          ) : (
            <button
              type="button"
              onClick={() => onNavigate && onNavigate('login')}
              className="text-xs font-serif font-bold uppercase tracking-wider text-stone-800 hover:underline"
            >
              Sign In
            </button>
          )}
        </div>
      </div>
    </header>
  )
}

export default Header
