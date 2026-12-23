import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { setApiBaseUrl, setAuthToken } from '../api/client'
import { AgentConnectionContext, type AgentConnectionContextValue } from './AgentConnectionContext'
import { AgentUnauthorizedError, defaultAgentBaseUrl, fetchSystemInfo } from './agentClient'
import { clearStoredConnection, loadStoredConnection, storeConnection } from './agentStorage'
import type { AgentConnectionStatus, AgentSystemInfo } from './types'

const POLL_INTERVAL_MS = 7000

export function AgentConnectionProvider({ children }: { children: ReactNode }) {
  const stored = useRef(loadStoredConnection()).current
  const [baseUrl, setBaseUrl] = useState(stored?.baseUrl ?? defaultAgentBaseUrl())
  const [token, setToken] = useState(stored?.token ?? '')
  const [status, setStatus] = useState<AgentConnectionStatus>(
    stored ? 'connecting' : 'disconnected',
  )
  const [systemInfo, setSystemInfo] = useState<AgentSystemInfo | null>(null)
  const [error, setError] = useState<string | null>(null)

  const attempt = useCallback(async (nextBaseUrl: string, nextToken: string) => {
    try {
      const info = await fetchSystemInfo(nextBaseUrl, nextToken)
      setApiBaseUrl(nextBaseUrl)
      setAuthToken(nextToken)
      setSystemInfo(info)
      setStatus('connected')
      setError(null)
      return true
    } catch (caught) {
      if (caught instanceof AgentUnauthorizedError) {
        setStatus('unauthorized')
        setError(caught.message)
      } else {
        setStatus('unreachable')
        setError(
          caught instanceof Error
            ? `${caught.message} If this page is served over HTTPS, your browser may be blocking the Private Network Access request — see docs/LOCAL_AGENT_SECURITY.md.`
            : 'Could not reach the local agent.',
        )
      }
      return false
    }
  }, [])

  const connect = useCallback(
    async (nextBaseUrl: string, nextToken: string) => {
      setBaseUrl(nextBaseUrl)
      setToken(nextToken)
      setStatus('connecting')
      setError(null)
      const ok = await attempt(nextBaseUrl, nextToken)
      if (ok) storeConnection({ baseUrl: nextBaseUrl, token: nextToken })
    },
    [attempt],
  )

  const disconnect = useCallback(() => {
    clearStoredConnection()
    setAuthToken(null)
    setSystemInfo(null)
    setStatus('disconnected')
    setError(null)
  }, [])

  // Silent reconnect on load, then background health polling while connected — a
  // disconnected site must stay fully usable (see ARCHITECTURE.md), so failures here
  // only ever update this panel's status, never throw into the app.
  useEffect(() => {
    if (stored) void attempt(stored.baseUrl, stored.token)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => {
    if (status !== 'connected') return
    const interval = setInterval(() => {
      void attempt(baseUrl, token)
    }, POLL_INTERVAL_MS)
    return () => clearInterval(interval)
  }, [status, baseUrl, token, attempt])

  const value = useMemo<AgentConnectionContextValue>(
    () => ({ status, systemInfo, error, baseUrl, connect, disconnect }),
    [status, systemInfo, error, baseUrl, connect, disconnect],
  )

  return <AgentConnectionContext.Provider value={value}>{children}</AgentConnectionContext.Provider>
}
