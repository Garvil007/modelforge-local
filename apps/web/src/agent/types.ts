/** Mirrors `GET /system` on the local agent — see `apps/api/app/routers/system.py`. */
export interface AgentGpuInfo {
  name: string
  memoryTotalBytes: number
  backend: string
}

export interface AgentSystemInfo {
  os: string
  osVersion: string
  architecture: string
  cpu: {
    name: string
    logicalCores: number | null
    physicalCores: number | null
  }
  ramTotalBytes: number
  ramAvailableBytes: number
  diskFreeBytes: number
  gpus: AgentGpuInfo[]
}

export type AgentConnectionStatus =
  'disconnected' | 'connecting' | 'connected' | 'unauthorized' | 'unreachable'

export interface AgentConnection {
  baseUrl: string
  token: string
}
