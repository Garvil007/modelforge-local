import type { AgentSystemInfo } from './types'

export const DEFAULT_AGENT_PORT = 8420

export function defaultAgentBaseUrl(port: number = DEFAULT_AGENT_PORT): string {
  return `http://127.0.0.1:${port}`
}

export class AgentUnauthorizedError extends Error {
  constructor() {
    super('The local agent rejected this pairing token.')
    this.name = 'AgentUnauthorizedError'
  }
}

/** Covers both "nothing is listening on that port" and a browser-level Private Network
 * Access block — `fetch` surfaces both as an opaque network `TypeError`, so the caller
 * can't tell them apart and the UI has to hint at both possible causes. */
export class AgentUnreachableError extends Error {
  constructor(baseUrl: string) {
    super(`Could not reach a local agent at ${baseUrl}.`)
    this.name = 'AgentUnreachableError'
  }
}

async function probe(baseUrl: string, signal?: AbortSignal): Promise<void> {
  let response: Response
  try {
    response = await fetch(`${baseUrl}/health`, { signal })
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error
    throw new AgentUnreachableError(baseUrl)
  }
  if (!response.ok) throw new AgentUnreachableError(baseUrl)
}

export async function checkHealth(baseUrl: string, signal?: AbortSignal): Promise<boolean> {
  try {
    await probe(baseUrl, signal)
    return true
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error
    return false
  }
}

/** Validates the pairing token by calling an authenticated route — `/health` is
 * pairing-exempt (see `apps/api/app/pairing.py`) so it can't tell us the token works. */
export async function fetchSystemInfo(
  baseUrl: string,
  token: string,
  signal?: AbortSignal,
): Promise<AgentSystemInfo> {
  await probe(baseUrl, signal)
  let response: Response
  try {
    response = await fetch(`${baseUrl}/system`, {
      headers: { Authorization: `Bearer ${token}` },
      signal,
    })
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error
    throw new AgentUnreachableError(baseUrl)
  }
  if (response.status === 401) throw new AgentUnauthorizedError()
  if (!response.ok) throw new AgentUnreachableError(baseUrl)
  return (await response.json()) as AgentSystemInfo
}
