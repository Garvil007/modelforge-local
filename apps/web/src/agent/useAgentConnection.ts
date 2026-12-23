import { useContext } from 'react'
import { AgentConnectionContext } from './AgentConnectionContext'

export function useAgentConnection() {
  const ctx = useContext(AgentConnectionContext)
  if (!ctx) throw new Error('useAgentConnection must be used within an AgentConnectionProvider')
  return ctx
}
