/**
 * In-memory Auth Bridge connecting AuthContext to the shared API client (`client.js`).
 *
 * Keeps access tokens strictly in memory (never reading localStorage) and avoids
 * circular imports between AuthContext and api/client.js.
 */

let _getAccessToken = () => null
let _refreshAccessToken = async () => null

export function registerApiAuthHandlers({ getAccessToken, refreshAccessToken }) {
  _getAccessToken = typeof getAccessToken === 'function' ? getAccessToken : () => null
  _refreshAccessToken =
    typeof refreshAccessToken === 'function' ? refreshAccessToken : async () => null
}

export function clearApiAuthHandlers() {
  _getAccessToken = () => null
  _refreshAccessToken = async () => null
}

export function getAuthAccessToken() {
  try {
    return _getAccessToken() || null
  } catch {
    return null
  }
}

export async function refreshAuthAccessToken() {
  try {
    return (await _refreshAccessToken()) || null
  } catch {
    return null
  }
}
