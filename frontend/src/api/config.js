/**
 * API Configuration Module
 *
 * Reads the backend settings from Vite environment variables (frontend/.env).
 *
 * Supports both:
 *   1. Explicit backend origin (e.g., VITE_API_BASE_URL=http://localhost:8000)
 *   2. Same-origin reverse-proxy mode in production builds (Nginx/Caddy proxying /api/*)
 *      when VITE_API_BASE_URL="/" or when VITE_API_BASE_URL="" in a production bundle.
 *
 * IMPORTANT: every VITE_ variable is copied into the browser code, so anyone
 * can read it. Never put passwords, API keys or other secrets in them.
 */

// Address of the FastAPI backend, e.g. http://localhost:8000 (or "/" for same-origin proxy)
export const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || '').trim()

// Production builds with empty VITE_API_BASE_URL (e.g. default frontend/Dockerfile behind Nginx)
// or explicit "/" intentionally use same-origin relative API paths.
export const IS_SAME_ORIGIN_API =
  API_BASE_URL === '/' || (Boolean(import.meta.env.PROD) && !API_BASE_URL)

// True whenever either an explicit backend origin or same-origin production mode is active.
export const HAS_API_CONFIG = Boolean(API_BASE_URL) || IS_SAME_ORIGIN_API

// Text to show in the UI when the address is missing
export const API_BASE_URL_LABEL = IS_SAME_ORIGIN_API
  ? 'Same-origin proxy (/api)'
  : API_BASE_URL || 'Not configured'

// Path that comes before /sources and /articles.
// The backend (app/main.py) serves the same routes under "/api" and "/api/v1",
// so either works; "/api" is the default.
export const API_PREFIX = import.meta.env.VITE_API_PREFIX || '/api'

/**
 * Joins the base URL and a path, making sure there is exactly one "/" between them.
 *
 * @param {string} path - Relative API route (e.g., '/health' or 'api/sources')
 * @returns {string} Full or same-origin URL, e.g. "http://localhost:8000/api/sources" or "/api/sources"
 */
export function getApiEndpoint(path = '') {
  const cleanPath = path.replace(/^\/+/, '')
  if (IS_SAME_ORIGIN_API) {
    return cleanPath ? `/${cleanPath}` : '/'
  }
  const cleanBase = API_BASE_URL.replace(/\/+$/, '')
  return cleanPath ? `${cleanBase}/${cleanPath}` : cleanBase
}

/**
 * Returns true ONLY if `targetUrl` points to a trusted first-party or configured API origin.
 * Prevents Authorization headers and HttpOnly cookies from ever being sent to untrusted hosts.
 *
 * @param {string} targetUrl
 * @returns {boolean}
 */
export function isTrustedApiOrigin(targetUrl) {
  if (!targetUrl || typeof targetUrl !== 'string') return false
  // Relative paths starting with a single "/" are always same-origin
  if (targetUrl.startsWith('/') && !targetUrl.startsWith('//')) {
    return true
  }
  try {
    const parsedTarget = new URL(targetUrl)
    if (parsedTarget.protocol !== 'http:' && parsedTarget.protocol !== 'https:') {
      return false
    }
    if (API_BASE_URL && API_BASE_URL !== '/') {
      const parsedBase = new URL(API_BASE_URL)
      if (parsedTarget.origin === parsedBase.origin) {
        return true
      }
    }
    if (typeof window !== 'undefined' && window.location?.origin) {
      if (parsedTarget.origin === window.location.origin) {
        return true
      }
    }
    return false
  } catch {
    return false
  }
}
