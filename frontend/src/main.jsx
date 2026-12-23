import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './styles/index.css'
import App from './App.jsx'
import ErrorBoundary from './components/ErrorBoundary'
import { installGlobalErrorListeners } from './monitoring/errorReporter'

// Report JavaScript errors and failed Promises that nothing else caught
installGlobalErrorListeners()

// Last-resort safety net: if the whole app fails to draw, show a safe message
// with an error reference instead of a blank screen. "Go to the Dashboard"
// reloads the app at its start page.
function reloadAtDashboard() {
  window.location.assign(window.location.pathname)
}

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <ErrorBoundary
      name="Parallax app"
      title="Parallax could not be shown."
      message="Something went wrong while starting the app. Your data is not affected. You can try again or reload the Dashboard."
      onGoHome={reloadAtDashboard}
    >
      <App />
    </ErrorBoundary>
  </StrictMode>,
)
