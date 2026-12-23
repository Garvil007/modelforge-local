import { createContext } from 'react'
import type { AgentConnectionStatus, AgentSystemInfo } from './types'

export interface AgentConnectionContextValue {
  status: AgentConnectionStatus
  systemInfo: AgentSystemInfo | null
  error: string | null
  baseUrl: string
  /** Attempts to pair with (or reconnect to) an agent at `baseUrl` using `token`. Persists
   * the pairing on success. */
  connect: (baseUrl: string, token: string) => Promise<void>
  disconnect: () => void
}

export const AgentConnectionContext = createContext<AgentConnectionContextValue | null>(null)
