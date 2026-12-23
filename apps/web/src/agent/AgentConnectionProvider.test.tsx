import { act, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AgentConnectionProvider } from './AgentConnectionProvider'
import { useAgentConnection } from './useAgentConnection'

const SYSTEM_INFO = {
  os: 'Linux',
  osVersion: '6.0',
  architecture: 'x86_64',
  cpu: { name: 'Test CPU', logicalCores: 4, physicalCores: 2 },
  ramTotalBytes: 1,
  ramAvailableBytes: 1,
  diskFreeBytes: 1,
  gpus: [],
}

function healthThenSystem(systemStatus = 200) {
  return vi
    .fn()
    .mockResolvedValueOnce(new Response(null, { status: 200 }))
    .mockResolvedValue(
      systemStatus === 200
        ? new Response(JSON.stringify(SYSTEM_INFO), { status: 200 })
        : new Response(null, { status: systemStatus }),
    )
}

function Probe() {
  const { status, error, connect, disconnect } = useAgentConnection()
  return (
    <div>
      <p data-testid="status">{status}</p>
      <p data-testid="error">{error ?? ''}</p>
      <button onClick={() => void connect('http://127.0.0.1:8420', 'the-token')}>connect</button>
      <button onClick={disconnect}>disconnect</button>
    </div>
  )
}

function renderProbe() {
  render(
    <AgentConnectionProvider>
      <Probe />
    </AgentConnectionProvider>,
  )
}

describe('AgentConnectionProvider', () => {
  beforeEach(() => localStorage.clear())
  afterEach(() => {
    localStorage.clear()
    vi.unstubAllGlobals()
  })

  it('starts disconnected with no stored pairing', async () => {
    vi.stubGlobal('fetch', vi.fn())
    renderProbe()
    expect(screen.getByTestId('status')).toHaveTextContent('disconnected')
  })

  it('connects successfully and persists the pairing', async () => {
    vi.stubGlobal('fetch', healthThenSystem())
    renderProbe()
    await act(async () => screen.getByText('connect').click())
    await waitFor(() => expect(screen.getByTestId('status')).toHaveTextContent('connected'))
    expect(JSON.parse(localStorage.getItem('modelforge.agent.connection')!)).toEqual({
      baseUrl: 'http://127.0.0.1:8420',
      token: 'the-token',
    })
  })

  it('reports unauthorized on a rejected token and does not persist it', async () => {
    vi.stubGlobal('fetch', healthThenSystem(401))
    renderProbe()
    await act(async () => screen.getByText('connect').click())
    await waitFor(() => expect(screen.getByTestId('status')).toHaveTextContent('unauthorized'))
    expect(localStorage.getItem('modelforge.agent.connection')).toBeNull()
  })

  it('reports unreachable when the agent cannot be reached', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')))
    renderProbe()
    await act(async () => screen.getByText('connect').click())
    await waitFor(() => expect(screen.getByTestId('status')).toHaveTextContent('unreachable'))
    expect(screen.getByTestId('error').textContent).toContain('Could not reach')
  })

  it('disconnects and clears the stored pairing', async () => {
    vi.stubGlobal('fetch', healthThenSystem())
    renderProbe()
    await act(async () => screen.getByText('connect').click())
    await waitFor(() => expect(screen.getByTestId('status')).toHaveTextContent('connected'))

    await act(async () => screen.getByText('disconnect').click())
    expect(screen.getByTestId('status')).toHaveTextContent('disconnected')
    expect(localStorage.getItem('modelforge.agent.connection')).toBeNull()
  })

  it('reconnects silently on mount when a pairing is already stored', async () => {
    localStorage.setItem(
      'modelforge.agent.connection',
      JSON.stringify({ baseUrl: 'http://127.0.0.1:8420', token: 'stored-token' }),
    )
    vi.stubGlobal('fetch', healthThenSystem())
    renderProbe()
    expect(screen.getByTestId('status')).toHaveTextContent('connecting')
    await waitFor(() => expect(screen.getByTestId('status')).toHaveTextContent('connected'))
  })
})
