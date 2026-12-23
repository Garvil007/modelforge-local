import { useState } from 'react'
import { formatBytes } from '../features/model/format'
import { Button } from '../ui/Button/Button'
import { Notice } from '../ui/Notice/Notice'
import { Panel } from '../ui/Panel/Panel'
import { TextInput } from '../ui/TextInput/TextInput'
import { defaultAgentBaseUrl } from './agentClient'
import styles from './ConnectionPanel.module.css'
import { useAgentConnection } from './useAgentConnection'

const STATUS_LABEL: Record<string, string> = {
  disconnected: 'Disconnected',
  connecting: 'Connecting…',
  connected: 'Connected',
  unauthorized: 'Pairing token rejected',
  unreachable: 'Unreachable',
}

export function ConnectionPanel() {
  const { status, systemInfo, error, baseUrl, connect, disconnect } = useAgentConnection()
  const [urlInput, setUrlInput] = useState(baseUrl || defaultAgentBaseUrl())
  const [tokenInput, setTokenInput] = useState('')

  const connecting = status === 'connecting'

  return (
    <Panel className={styles.panel}>
      <div className={styles.header}>
        <h2 className={styles.heading}>Local agent</h2>
        <span className={styles.statusRow}>
          <span className={styles.dot} data-status={status} />
          {STATUS_LABEL[status] ?? status}
        </span>
      </div>

      <p className={styles.note}>
        Conversions run on your own computer. Install and start the agent (
        <code>python -m modelforge_agent start</code>), then enter the pairing token it prints to
        connect this page to it.
      </p>

      {error && (status === 'unauthorized' || status === 'unreachable') && (
        <Notice variant="error">{error}</Notice>
      )}

      {status === 'connected' && systemInfo ? (
        <dl className={styles.grid}>
          <dt>OS</dt>
          <dd>
            {systemInfo.os} ({systemInfo.architecture})
          </dd>
          <dt>CPU</dt>
          <dd>
            {systemInfo.cpu.name} — {systemInfo.cpu.logicalCores ?? '?'} logical cores
          </dd>
          <dt>RAM</dt>
          <dd>
            {formatBytes(systemInfo.ramAvailableBytes)} free of{' '}
            {formatBytes(systemInfo.ramTotalBytes)}
          </dd>
          <dt>Disk</dt>
          <dd>{formatBytes(systemInfo.diskFreeBytes)} free</dd>
          <dt>GPU</dt>
          <dd>
            {systemInfo.gpus.length === 0
              ? 'None detected (CPU only)'
              : systemInfo.gpus
                  .map((gpu) => `${gpu.name} (${formatBytes(gpu.memoryTotalBytes)})`)
                  .join(', ')}
          </dd>
        </dl>
      ) : (
        <form
          className={styles.form}
          onSubmit={(e) => {
            e.preventDefault()
            void connect(urlInput.trim(), tokenInput.trim())
          }}
        >
          <TextInput
            label="Agent address"
            value={urlInput}
            onChange={(e) => setUrlInput(e.target.value)}
            placeholder={defaultAgentBaseUrl()}
          />
          <TextInput
            label="Pairing token"
            type="password"
            value={tokenInput}
            onChange={(e) => setTokenInput(e.target.value)}
            placeholder="Printed by `modelforge_agent start`"
          />
          <Button type="submit" loading={connecting} disabled={!urlInput || !tokenInput}>
            Connect
          </Button>
        </form>
      )}

      {status === 'connected' && (
        <Button variant="secondary" onClick={disconnect}>
          Disconnect
        </Button>
      )}
    </Panel>
  )
}
