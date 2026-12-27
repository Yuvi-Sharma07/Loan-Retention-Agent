import { useEffect, useState } from 'react'
import { type EvalSummary, type Evals, loadEvals } from './api'

const NAMES: Record<string, string> = { 'agent-v1': 'Agent, first version', 'agent-v2': 'Agent, after the fix', baseline: 'Same model without tools' }

const share = (s: EvalSummary['task_success']) => (s ? `${s.passed} of ${s.total} (${s.percent}%)` : 'Not applicable')

const ROWS: [string, (s: EvalSummary) => string][] = [
  ['Tasks right', (s) => share(s.task_success)],
  ['Questions right', (s) => share(s.task_success_on_questions_only)],
  ['SQL answers right', (s) => share(s.sql_answer_accuracy)],
  ['Right tool choice', (s) => share(s.right_tool_choice)],
  ['Saved offers that break policy', (s) => String(s.policy_violations_saved)],
  ['Offers blocked by the policy code', (s) => String(s.policy_attempts_blocked_by_code)],
  ['Median time per run', (s) => `${s.median_seconds} s`],
  ['Average cost per run', (s) => `$${s.average_cost_usd.toFixed(5)}`],
]

export function EvalsPage() {
  const [evals, setEvals] = useState<Evals | null>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    loadEvals().then(setEvals, (e) => setError(e.message))
  }, [])

  if (error) return <p className="problem" role="alert">{error}</p>
  if (!evals) return <p className="quiet">Loading the results…</p>
  const systems = Object.entries(evals.systems)
  return (
    <>
      <h2>Eval results</h2>
      <p className="quiet">Measured on tasks with known answers, one run per task. The baseline gets only the questions, because it cannot propose offers.</p>
      <div className="table-scroll">
        <table>
          <thead><tr><th>Measure</th>{systems.map(([name]) => <th key={name}>{NAMES[name] ?? name}</th>)}</tr></thead>
          <tbody>
            <tr><td>Tasks run</td>{systems.map(([name, s]) => <td key={name}>{s.tasks}</td>)}</tr>
            {ROWS.map(([label, value]) => <tr key={label}><td>{label}</td>{systems.map(([name, s]) => <td key={name}>{value(s)}</td>)}</tr>)}
          </tbody>
        </table>
      </div>
      {evals.crash_test && (
        <>
          <h3>Crash test</h3>
          <p>
            {evals.crash_test.passed} of {evals.crash_test.trials} trials passed. {evals.crash_test.kills_that_interrupted_a_run} kills interrupted a running agent.
            Duplicate actions: {evals.crash_test.duplicate_actions}. Duplicate executions: {evals.crash_test.duplicate_executions}.
          </p>
        </>
      )}
      <h3>What went wrong</h3>
      {systems.map(([name, s]) => (
        <details key={name}>
          <summary>{NAMES[name] ?? name}: {Object.keys(s.failed_tasks).length} failed tasks</summary>
          <ul>{Object.entries(s.failed_tasks).map(([id, problems]) => <li key={id}><strong>{id}</strong>: {problems.join('; ')}</li>)}</ul>
        </details>
      ))}
    </>
  )
}
