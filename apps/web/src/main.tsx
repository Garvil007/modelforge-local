import { QueryClientProvider } from '@tanstack/react-query'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import { apiClient } from './api/client.ts'
import { createQueryClient } from './api/queryClient.ts'
import App from './App.tsx'
import { AgentConnectionProvider } from './agent/AgentConnectionProvider.tsx'
import { ErrorBoundary } from './app/ErrorBoundary.tsx'
import { AuthProvider } from './auth/AuthProvider.tsx'
import { setCatalog, type Catalog } from './features/catalog/types.ts'
import { ThemeProvider } from './ui/theme/ThemeProvider.tsx'
import { ToastProvider } from './ui/toast/ToastProvider.tsx'
import './styles/tokens.css'

const queryClient = createQueryClient()

async function enableMocking(): Promise<void> {
  if (import.meta.env.VITE_USE_MOCKS !== 'true') return
  const { worker } = await import('./mocks/browser')
  await worker.start({ onUnhandledFrame: 'bypass' })
}

/** `catalog.types.ts` already defaults `CATALOG` to the bundled `generated/catalog.json`
 * snapshot, so the site's operation catalog works with no agent connected at all (per
 * ARCHITECTURE.md: the public site must stay usable while disconnected). This only
 * upgrades to the live agent's catalog when one happens to already be reachable at
 * startup — a failure here (no agent yet, PNA block, wrong port) must never stop the
 * app from rendering, so it's swallowed rather than chained into the render promise. */
async function loadCatalog(): Promise<void> {
  try {
    setCatalog(await apiClient.get<Catalog>('/catalog'))
  } catch {
    // Static bundled catalog stands in. The agent connection panel surfaces the real
    // disconnected state separately.
  }
}

enableMocking()
  .then(loadCatalog)
  .then(() => {
    createRoot(document.getElementById('root')!).render(
      <StrictMode>
        <ErrorBoundary>
          <QueryClientProvider client={queryClient}>
            <ThemeProvider>
              <ToastProvider>
                <BrowserRouter>
                  <AuthProvider>
                    <AgentConnectionProvider>
                      <App />
                    </AgentConnectionProvider>
                  </AuthProvider>
                </BrowserRouter>
              </ToastProvider>
            </ThemeProvider>
          </QueryClientProvider>
        </ErrorBoundary>
      </StrictMode>,
    )
  })
