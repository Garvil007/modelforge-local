import { Link } from 'react-router-dom'
import { useAgentConnection } from '../../agent/useAgentConnection'
import styles from './AgentStatusBadge.module.css'

const LABEL: Record<string, string> = {
  disconnected: 'Agent: not connected',
  connecting: 'Agent: connecting…',
  connected: 'Agent: connected',
  unauthorized: 'Agent: pairing failed',
  unreachable: 'Agent: unreachable',
}

/** Quick link to Settings' full connection panel — visible on every page, including
 * ones that don't need the agent, since whether it's connected is relevant everywhere
 * conversions might run. */
export function AgentStatusBadge() {
  const { status } = useAgentConnection()
  return (
    <Link to="/settings" className={styles.badge} data-status={status}>
      <span className={styles.dot} />
      {LABEL[status] ?? status}
    </Link>
  )
}
