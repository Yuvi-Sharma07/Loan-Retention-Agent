import { useEffect, useState } from 'react'
import { type ActionStatus, type Run, request } from './api'
import { RunView } from './RunView'

type Recording = Run & { model: string }

const LONGEST_WAIT = 1500 // milliseconds; real waits were often longer

/** The run as it looked after its first `count` events. */
function runAt(run: Run, count: number): Run {
  const events = run.events.slice(0, count)
  const status: Record<number, ActionStatus> = {}
  for (const { event, detail } of events) {
    if (event === 'offer_proposed') status[detail.action_id] = 'pending'
    if (event.startsWith('action_')) status[detail.action_id] = event.slice('action_'.length) as ActionStatus
  }
  const done = count >= run.events.length
  return {
    ...run,
    events,
    status: done ? 'finished' : 'running',
    answer: done ? run.answer : '',
    actions: run.actions.filter((a) => status[a.action_id]).map((a) => ({ ...a, status: status[a.action_id] })),
  }
}

export function ReplayPage() {
  const [recording, setRecording] = useState<{ runs: Recording[] } | null>(null)
  const [chosen, setChosen] = useState(0)
  const [count, setCount] = useState(1)
  const [error, setError] = useState('')

  useEffect(() => {
    request<{ runs: Recording[] }>('demo/runs.json').then(setRecording, (e) => setError(e.message))
  }, [])

  const run = recording?.runs[chosen]
  useEffect(() => {
    if (!run || count >= run.events.length) return
    const wait = Date.parse(run.events[count].created_at) - Date.parse(run.events[count - 1].created_at)
    const timer = window.setTimeout(() => setCount(count + 1), Math.min(Math.max(wait, 200), LONGEST_WAIT))
    return () => window.clearTimeout(timer)
  }, [run, count])

  if (error) return <p className="problem" role="alert">{error}</p>
  if (!recording || !run) return <p className="quiet">Loading the recorded runs…</p>
  return (
    <>
      <div className="replay-controls">
        <label>
          Recorded run
          <select value={chosen} onChange={(e) => { setChosen(Number(e.target.value)); setCount(1) }}>
            {recording.runs.map((r, i) => <option key={r.id} value={i}>{r.goal}</option>)}
          </select>
        </label>
        <button onClick={() => setCount(1)}>Play again</button>
        <button className="link" onClick={() => setCount(run.events.length)}>Skip to the end</button>
      </div>
      <p className="quiet">Recorded on {new Date(run.events[0].created_at).toLocaleDateString()} with {run.model}. Long waits are shortened. The approvals and rejections are test decisions.</p>
      <RunView run={runAt(run, count)} />
    </>
  )
}
