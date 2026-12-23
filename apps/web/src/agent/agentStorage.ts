import type { AgentConnection } from './types'

const STORAGE_KEY = 'modelforge.agent.connection'

/** Persists the pairing so a reload reconnects automatically. The token is the same
 * bearer secret `apps/api/app/pairing.py` prints on first run — equivalent in
 * sensitivity to a session cookie, so it lives in `localStorage` scoped to this site's
 * origin only, same trust boundary as the rest of this browser-only app. */
export function loadStoredConnection(): AgentConnection | null {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return null
    const parsed = JSON.parse(raw) as Partial<AgentConnection>
    if (typeof parsed.baseUrl !== 'string' || typeof parsed.token !== 'string') return null
    return { baseUrl: parsed.baseUrl, token: parsed.token }
  } catch {
    return null
  }
}

export function storeConnection(connection: AgentConnection): void {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(connection))
  } catch {
    // storage unavailable (private mode, quota) — pairing just won't survive a reload
  }
}

export function clearStoredConnection(): void {
  try {
    localStorage.removeItem(STORAGE_KEY)
  } catch {
    // ignore
  }
}
