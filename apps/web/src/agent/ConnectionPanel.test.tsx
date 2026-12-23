import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AgentConnectionProvider } from './AgentConnectionProvider'
import { ConnectionPanel } from './ConnectionPanel'

afterEach(() => {
  localStorage.clear()
  vi.unstubAllGlobals()
})
beforeEach(() => localStorage.clear())

function fillForm() {
  fireEvent.change(screen.getByLabelText('Agent address'), {
    target: { value: 'http://127.0.0.1:8420' },
  })
  fireEvent.change(screen.getByLabelText('Pairing token'), { target: { value: 'a-token' } })
}

describe('ConnectionPanel', () => {
  it('shows a disconnected form by default and connects on submit', async () => {
    const systemInfo = {
      os: 'Windows',
      osVersion: '10',
      architecture: 'AMD64',
      cpu: { name: 'Test CPU', logicalCores: 8, physicalCores: 4 },
      ramTotalBytes: 16_000_000_000,
      ramAvailableBytes: 8_000_000_000,
      diskFreeBytes: 100_000_000_000,
      gpus: [],
    }
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValueOnce(new Response(null, { status: 200 }))
        .mockResolvedValue(new Response(JSON.stringify(systemInfo), { status: 200 })),
    )

    render(
      <AgentConnectionProvider>
        <ConnectionPanel />
      </AgentConnectionProvider>,
    )

    expect(screen.getByText('Disconnected')).toBeInTheDocument()
    fillForm()
    await act(async () => screen.getByText('Connect').click())

    await waitFor(() => expect(screen.getByText('Connected')).toBeInTheDocument())
    expect(screen.getByText(/Test CPU/)).toBeInTheDocument()
  })

  it('shows an error notice when the agent is unreachable', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')))

    render(
      <AgentConnectionProvider>
        <ConnectionPanel />
      </AgentConnectionProvider>,
    )

    fillForm()
    await act(async () => screen.getByText('Connect').click())

    await waitFor(() => expect(screen.getByRole('alert')).toBeInTheDocument())
    expect(screen.getByRole('alert').textContent).toContain('Could not reach')
  })
})
