import '@fontsource/mukta/400.css'
import '@fontsource/mukta/600.css'
import '@fontsource/mukta/700.css'
import './styles.css'
import { StrictMode, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { isDemo } from './api'
import { AuditPage } from './AuditPage'
import { EvalsPage } from './EvalsPage'
import { LivePage } from './LivePage'
import { ReplayPage } from './ReplayPage'

const PAGES = { run: isDemo ? 'Replay' : 'Run the agent', audit: 'Audit log', evals: 'Eval results' }

function App() {
  const [page, setPage] = useState<keyof typeof PAGES>('run')
  return (
    <>
      {isDemo && <p className="demo-banner"><strong>This is a replay of recorded runs.</strong> Nothing here is live: no model is called and no decision can be made.</p>}
      <header className="top">
        <h1>Loan Retention Agent</h1>
        <nav>
          {Object.entries(PAGES).map(([key, name]) => (
            <button key={key} className="tab" aria-current={page === key ? 'page' : undefined} onClick={() => setPage(key as keyof typeof PAGES)}>{name}</button>
          ))}
        </nav>
      </header>
      <main>
        {page === 'run' && (isDemo ? <ReplayPage /> : <LivePage />)}
        {page === 'audit' && <AuditPage />}
        {page === 'evals' && <EvalsPage />}
      </main>
      <footer>All customers and loans are synthetic. Executing an offer is simulated: no message is ever sent.</footer>
    </>
  )
}

createRoot(document.getElementById('root')!).render(<StrictMode><App /></StrictMode>)
