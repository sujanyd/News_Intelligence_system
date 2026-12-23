import React, { useCallback, useEffect, useRef, useState } from 'react'
import Sidebar from './components/Sidebar'
import Header from './components/Header'
import Footer from './components/Footer'
import Dashboard from './pages/Dashboard'
import Articles from './pages/Articles'
import Sources from './pages/Sources'
import Stories from './pages/Stories'
import Comparisons from './pages/Comparisons'
import Reports from './pages/Reports'
import UserWorkspace from './pages/UserWorkspace'
import AdminPortal from './pages/AdminPortal'
import Login from './pages/Login'
import Register from './pages/Register'
import { AuthProvider } from './context/AuthContext'
import CommandPalette from './components/CommandPalette'
import ErrorBoundary from './components/ErrorBoundary'
import { NavigationContext } from './navigation'
import { usePrintReveal } from './usePrintReveal'
import { useTilt } from './useTilt'
import { hashToPage, pageToHash } from './utils/pageUrl'
import './styles/App.css'
import './styles/refresh.css'
import './styles/depth.css'
import './styles/monitoring.css'

/**
 * Root Application Component
 * 
 * Manages active navigation state and coordinates the responsive layout shell:
 * - Left Sidebar (desktop) & Slide-out drawer (mobile)
 * - Top Header bar with project title and breadcrumb
 * - Main view area for Dashboard, Articles, Stories, Sources, Comparisons, Reports
 * - Footer with environment status
 */
export function App() {
  // The open page, what it should show first (params), and a counter that
  // makes the page start again when the same page is opened with new params.
  // The first page comes from the URL (e.g. #/articles?sourceId=3).
  const [page, setPage] = useState(() => ({ ...hashToPage(window.location.hash), visit: 0 }))
  const activeTab = page.tab

  // Opens a page, e.g. navigate('stories', { name: 'event', eventId: 12 }),
  // and adds it to the browser history so Back / Forward work
  const navigate = useCallback((tab, params = null) => {
    const hash = pageToHash(tab, params)
    if (window.location.hash !== hash) window.history.pushState(null, '', hash)
    setPage((current) => ({ tab, params, visit: current.visit + 1 }))
    window.scrollTo(0, 0)
  }, [])

  // Back / Forward (or editing the URL): open the page the URL now points to
  useEffect(() => {
    function handleUrlChange() {
      setPage((current) => ({ ...hashToPage(window.location.hash), visit: current.visit + 1 }))
      window.scrollTo(0, 0)
    }
    window.addEventListener('popstate', handleUrlChange)
    return () => window.removeEventListener('popstate', handleUrlChange)
  }, [])

  // Apply noindex directive on private/auth routes (not a security control; backend enforces RBAC)
  useEffect(() => {
    const privateTabs = new Set(['admin', 'workspace', 'login', 'register'])
    let meta = document.querySelector('meta[name="robots"]')
    if (!meta) {
      meta = document.createElement('meta')
      meta.setAttribute('name', 'robots')
      document.head.appendChild(meta)
    }
    meta.setAttribute('content', privateTabs.has(activeTab) ? 'noindex, nofollow' : 'index, follow')
  }, [activeTab])
  const setActiveTab = (tab) => navigate(tab)

  // Cards and sections are "printed" as they scroll into view
  const mainRef = useRef(null)
  usePrintReveal(mainRef)
  // The stat cards lean toward the pointer
  useTilt(mainRef)

  // Quick jump box (Ctrl+K / ⌘K)
  const [isPaletteOpen, setIsPaletteOpen] = useState(false)
  const openPalette = useCallback(() => setIsPaletteOpen(true), [])
  const closePalette = useCallback(() => setIsPaletteOpen(false), [])
  const [isMobileSidebarOpen, setIsMobileSidebarOpen] = useState(false)

  const renderActivePage = () => {
    switch (activeTab) {
      case 'dashboard':
        return <Dashboard onNavigate={setActiveTab} />
      case 'articles':
        return (
          <Articles
            key={page.visit}
            initialSourceId={page.params?.sourceId}
            initialArticleId={page.params?.articleId}
          />
        )
      case 'stories':
        return <Stories key={page.visit} initialView={page.params} />
      case 'sources':
        return <Sources />
      case 'comparisons':
        return <Comparisons key={page.visit} initialComparisonId={page.params?.comparisonId} />
      case 'reports':
        return <Reports key={page.visit} initialReportId={page.params?.reportId} />
      case 'workspace':
        return <UserWorkspace onNavigate={setActiveTab} />
      case 'admin':
        return <AdminPortal onNavigate={setActiveTab} />
      case 'login':
        return <Login onNavigate={setActiveTab} />
      case 'register':
        return <Register onNavigate={setActiveTab} />
      default:
        return <Dashboard onNavigate={setActiveTab} />
    }
  }

  return (
    <AuthProvider>
      <NavigationContext.Provider value={navigate}>
        <div className="app-layout">
          {/* Sidebar Navigation */}
          <Sidebar
            activeTab={activeTab}
            onSelectTab={setActiveTab}
            isMobileOpen={isMobileSidebarOpen}
            onCloseMobile={() => setIsMobileSidebarOpen(false)}
          />

          {/* Main Content Column */}
          <div className="app-main-wrapper">
            <Header
              activeTab={activeTab}
              onToggleMobileMenu={() => setIsMobileSidebarOpen(!isMobileSidebarOpen)}
              onOpenPalette={openPalette}
              onNavigate={setActiveTab}
            />

            <main className="main-content" id="main-content-area" ref={mainRef}>
              {/* key: each page (and each visit) fades in on its own */}
              <div key={`${activeTab}-${page.visit}`} className="page-enter">
                <ErrorBoundary name={`${activeTab} page`} onGoHome={() => navigate('dashboard')}>
                  {renderActivePage()}
                </ErrorBoundary>
              </div>
            </main>

            <Footer />
          </div>
        </div>
        <CommandPalette
          isOpen={isPaletteOpen}
          onOpen={openPalette}
          onClose={closePalette}
          onNavigate={navigate}
        />
      </NavigationContext.Provider>
    </AuthProvider>
  )
}

export default App
