import { useEffect, useState } from 'react'
import { type Event, type Run, isDemo, request } from './api'
import { describe } from './RunView'

async function loadEvents(): Promise<Event[]> {
  if (!isDemo) return request('/api/audit-logs')
  // Recordings can come from different databases, so the log ids can repeat.
  const { runs } = await request<{ runs: Run[] }>('demo/runs.json')
  return runs.flatMap((r) => r.events.map((e) => ({ ...e, run_id: r.id }))).sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at) || b.log_id - a.log_id)
}

export function AuditPage() {
  const [events, setEvents] = useState<Event[] | null>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    loadEvents().then(setEvents, (e) => setError(e.message))
  }, [])

  if (error) return <p className="problem" role="alert">{error}</p>
  if (!events) return <p className="quiet">Loading the audit log…</p>
  if (events.length === 0) return <p className="quiet">Nothing has happened yet. Start a run first.</p>
  return (
    <>
      <h2>Audit log</h2>
      <p className="quiet">{isDemo ? 'Every event of the recorded runs' : 'The latest 200 events'}, newest first.</p>
      <div className="table-scroll">
        <table>
          <thead><tr><th>Time</th><th>Run</th><th>Who</th><th>What happened</th></tr></thead>
          <tbody>
            {events.map((e) => (
              <tr key={`${e.run_id}-${e.log_id}`}>
                <td>{new Date(e.created_at).toLocaleString()}</td>
                <td>{e.run_id?.slice(0, 8)}</td>
                <td>{isDemo && e.actor === 'human' ? 'tester' : e.actor}</td>
                <td>{describe(e).title}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  )
}
