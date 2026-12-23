import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  AgentUnauthorizedError,
  AgentUnreachableError,
  checkHealth,
  defaultAgentBaseUrl,
  fetchSystemInfo,
} from './agentClient'

afterEach(() => vi.unstubAllGlobals())

describe('defaultAgentBaseUrl', () => {
  it('builds a localhost URL from the configured agent port', () => {
    expect(defaultAgentBaseUrl()).toBe('http://127.0.0.1:8420')
    expect(defaultAgentBaseUrl(9000)).toBe('http://127.0.0.1:9000')
  })
})

describe('checkHealth', () => {
  it('returns true when /health responds ok', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(null, { status: 200 })))
    await expect(checkHealth('http://127.0.0.1:8420')).resolves.toBe(true)
  })

  it('returns false when the agent is unreachable (network error)', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')))
    await expect(checkHealth('http://127.0.0.1:8420')).resolves.toBe(false)
  })
})

describe('fetchSystemInfo', () => {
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

  it('returns system info when the token is accepted', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(new Response(null, { status: 200 })) // /health probe
      .mockResolvedValueOnce(new Response(JSON.stringify(systemInfo), { status: 200 }))
    vi.stubGlobal('fetch', fetchMock)

    await expect(fetchSystemInfo('http://127.0.0.1:8420', 'good-token')).resolves.toEqual(
      systemInfo,
    )
    expect(fetchMock.mock.calls[1][1]?.headers).toMatchObject({
      Authorization: 'Bearer good-token',
    })
  })

  it('throws AgentUnauthorizedError on a 401', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(new Response(null, { status: 200 }))
      .mockResolvedValueOnce(new Response(null, { status: 401 }))
    vi.stubGlobal('fetch', fetchMock)

    await expect(fetchSystemInfo('http://127.0.0.1:8420', 'bad-token')).rejects.toBeInstanceOf(
      AgentUnauthorizedError,
    )
  })

  it('throws AgentUnreachableError when the agent cannot be reached at all', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')))
    await expect(fetchSystemInfo('http://127.0.0.1:8420', 'token')).rejects.toBeInstanceOf(
      AgentUnreachableError,
    )
  })
})
