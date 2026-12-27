import { type FormEvent, useEffect, useState } from 'react'
import { type Run, type RunListItem, request, time } from './api'
import { RunView } from './RunView'

export function LivePage() {
  const [goal, setGoal] = useState('Reduce churn among our riskiest customers')
  const [budget, setBudget] = useState('50000')
  const [runId, setRunId] = useState<string | null>(null)
  const [run, setRun] = useState<Run | null>(null)
  const [recent, setRecent] = useState<RunListItem[]>([])
  const [error, setError] = useState('')
  const [round, setRound] = useState(0) // goes up when we start, decide or resume, to begin asking again

  useEffect(() => {
    request<RunListItem[]>('/api/runs').then(setRecent, (e) => setError(e.message))
  }, [runId])

  // Ask for the run every second while it is working.
  useEffect(() => {
    if (!runId) return
    let timer = 0
    let active = true
    const ask = async () => {
      try {
        const latest = await request<Run>(`/api/runs/${runId}`)
        if (!active) return
        setRun(latest)
        if (latest.status === 'running') timer = window.setTimeout(ask, 1000)
      } catch (e) {
        if (active) setError((e as Error).message)
      }
    }
    ask()
    return () => {
      active = false
      window.clearTimeout(timer)
    }
  }, [runId, round])

  async function send(action: () => Promise<{ id: string }>) {
    setError('')
    try {
      const { id } = await action()
      setRunId(id)
      setRound((r) => r + 1)
    } catch (e) {
      setError((e as Error).message)
    }
  }

  function start(e: FormEvent) {
    e.preventDefault()
    setRun(null)
    send(() => request('/api/runs', { goal, budget: Number(budget) }))
  }

  return (
    <>
      <form className="goal" onSubmit={start}>
        <label className="goal-text">
          Goal
          <textarea rows={2} required minLength={5} value={goal} onChange={(e) => setGoal(e.target.value)} />
        </label>
        <label>
          Budget in rupees
          <input type="number" required min={1} value={budget} onChange={(e) => setBudget(e.target.value)} />
        </label>
        <button disabled={run?.status === 'running'}>Start the agent</button>
      </form>
      {error && <p className="problem" role="alert">{error}</p>}
      {run && (
        <>
          <RunView run={run} onDecide={(decisions) => send(() => request(`/api/runs/${run.id}/decisions`, { decisions }))} />
          {run.status === 'stopped' && (
            <div className="problem" role="alert">
              <p>{run.error ?? 'The program stopped during this run.'} Finished steps are saved.</p>
              {run.events.length > 0 && <button onClick={() => send(() => request(`/api/runs/${run.id}/resume`, {}))}>Continue this run</button>}
            </div>
          )}
        </>
      )}
      {recent.length > 0 && (
        <section>
          <h3>Earlier runs</h3>
          <ul className="recent">
            {recent.map((r) => (
              <li key={r.id}>
                <button className="link" onClick={() => setRunId(r.id)}>{r.goal}</button> <time>{new Date(r.started_at).toLocaleDateString()} {time(r.started_at)}</time>
              </li>
            ))}
          </ul>
        </section>
      )}
    </>
  )
}
