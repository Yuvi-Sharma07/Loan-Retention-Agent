import { useState } from 'react'
import { type Action, type Event, type Run, isDemo, rupees, time } from './api'

// The decisions in the recorded runs were made while testing, not by a loan officer.
const DECIDED_BY = isDemo ? 'as a test decision' : 'by a human'

const STATUS_TEXT = { running: 'Working', waiting: 'Waiting for your decision', finished: 'Finished', stopped: 'Stopped early' }

/** Shows one run: the budget, every step so far, and the offers. Used by the live page and the replay. */
export function RunView({ run, onDecide }: { run: Run; onDecide?: (decisions: Record<string, string>) => void }) {
  // A run that hit a limit has ended, but it must not look like a success.
  const stopReason = run.events.find((e) => e.event === 'run_finished')?.detail.stop_reason ?? 'finished'
  const cutShort = run.status === 'finished' && stopReason !== 'finished'
  return (
    <section className="run">
      <header className="run-head">
        <h2>{run.goal}</h2>
        <p className={`run-status is-${cutShort ? 'stopped' : run.status}`} role="status">{cutShort ? `Not completed: ${stopReason}` : STATUS_TEXT[run.status]}</p>
      </header>
      {run.budget > 0 && <Budget budget={run.budget} actions={run.actions} />}
      <div className="run-columns">
        <Steps events={run.events} running={run.status === 'running'} />
        <Offers key={run.id} run={run} onDecide={onDecide} />
      </div>
    </section>
  )
}

function Budget({ budget, actions }: { budget: number; actions: Action[] }) {
  const counted = actions.filter((a) => a.status !== 'rejected' && a.status !== 'failed')
  const used = counted.reduce((sum, a) => sum + a.cost, 0)
  return (
    <figure className="budget">
      <div className="budget-bar" aria-hidden="true">
        {counted.map((a) => (
          <span key={a.action_id} className={`budget-part is-${a.status}`} style={{ width: `${(100 * a.cost) / budget}%` }} title={`Customer ${a.customer_id}: ${rupees(a.cost)}`} />
        ))}
      </div>
      <figcaption>
        <strong>{rupees(used)}</strong> of {rupees(budget)} {counted.length === 0 ? 'used' : counted.some((a) => a.status === 'pending') ? 'proposed' : 'committed'}
      </figcaption>
    </figure>
  )
}

function Steps({ events, running }: { events: Event[]; running: boolean }) {
  // The server also logs offer_proposed, but the propose_offer tool call already shows it.
  const visible = events.filter((e) => e.event !== 'offer_proposed')
  return (
    <div>
      <h3>What the agent did</h3>
      <ol className="steps">
        {visible.map((e) => <Step key={e.log_id} event={e} />)}
        {running && <li className="step is-working">Thinking about the next step…</li>}
      </ol>
      {visible.length === 0 && !running && <p className="quiet">No steps were saved for this run.</p>}
    </div>
  )
}

function Step({ event }: { event: Event }) {
  const { title, text, tone } = describe(event)
  return (
    <li className={`step ${tone ?? ''}`}>
      <time>{time(event.created_at)}</time>
      {text ? (
        <details>
          <summary>{title}</summary>
          <pre>{text}</pre>
        </details>
      ) : (
        <span>{title}</span>
      )}
    </li>
  )
}

export function describe({ event, detail }: Event): { title: string; text?: string; tone?: 'is-bad' | 'is-good' } {
  switch (event) {
    case 'plan':
      return { title: 'Made a plan', text: detail.plan }
    case 'tool_called':
      return { title: `${detail.tool} ${shortArguments(detail.arguments)}`, text: `Input\n${pretty(detail.arguments)}\n\nResult\n${pretty(detail.result)}`, tone: detail.is_error ? 'is-bad' : undefined }
    case 'offer_refused':
      return { title: `Policy blocked an offer for customer ${detail.arguments.customer_id}`, text: detail.reason, tone: 'is-bad' }
    case 'repeat_refused':
      return { title: `Repeated call to ${detail.tool} blocked`, text: pretty(detail.arguments), tone: 'is-bad' }
    case 'action_approved':
      return { title: `Offer ${detail.action_id} approved ${DECIDED_BY}`, tone: 'is-good' }
    case 'action_rejected':
      return { title: `Offer ${detail.action_id} rejected ${DECIDED_BY}` }
    case 'action_executed':
      return { title: `Offer ${detail.action_id} executed (simulated)`, tone: 'is-good' }
    case 'action_failed':
      return { title: `Offer ${detail.action_id} not executed`, text: detail.outcome, tone: 'is-bad' }
    case 'offer_proposed':
      return { title: `Offer ${detail.action_id} saved for customer ${detail.customer_id}, waiting for approval` }
    case 'run_finished':
      return { title: `Run ended: ${detail.stop_reason}, ${detail.model_calls} model calls, $${detail.cost_usd.toFixed(4)}` }
    default:
      return { title: event, text: pretty(detail) }
  }
}

function shortArguments(args: Record<string, unknown>) {
  const text = Object.entries(args).filter(([key]) => key !== 'reason').map(([key, value]) => (key === 'query' ? String(value) : `${key}: ${value}`)).join(', ')
  return text.length > 90 ? `${text.slice(0, 90)}…` : text
}

function pretty(value: unknown) {
  if (typeof value !== 'string') return JSON.stringify(value, null, 2)
  try {
    return JSON.stringify(JSON.parse(value), null, 2)
  } catch {
    return value // long results are cut in the log, so they may not be valid JSON
  }
}

function Offers({ run, onDecide }: { run: Run; onDecide?: (decisions: Record<string, string>) => void }) {
  const [choices, setChoices] = useState<Record<string, string>>({})
  const pending = run.actions.filter((a) => a.status === 'pending')
  const canDecide = run.status === 'waiting' && onDecide !== undefined
  const open = pending.filter((a) => !choices[a.action_id]).length
  return (
    <div>
      <h3>Offers</h3>
      {run.actions.length === 0 && <p className="quiet">{run.status === 'running' ? 'No offers yet.' : 'The agent proposed no offers.'}</p>}
      <ul className="offers">
        {run.actions.map((a) => (
          <li key={a.action_id} className="offer">
            <div className="offer-line">
              <strong>{a.offer}</strong>
              <span>{rupees(a.cost)}</span>
            </div>
            <p>Customer {a.customer_id}. {a.reason}</p>
            {canDecide && a.status === 'pending' ? (
              <fieldset>
                <legend className="hidden">Decision for customer {a.customer_id}</legend>
                {['approve', 'reject'].map((choice) => (
                  <label key={choice} className={`choice is-${choice}`}>
                    <input type="radio" name={`action-${a.action_id}`} checked={choices[a.action_id] === choice} onChange={() => setChoices({ ...choices, [a.action_id]: choice })} />
                    {choice === 'approve' ? 'Approve' : 'Reject'}
                  </label>
                ))}
              </fieldset>
            ) : (
              <p className={`offer-status is-${a.status}`}>{a.status === 'executed' ? 'Executed (simulated)' : a.status[0].toUpperCase() + a.status.slice(1)}{a.status === 'failed' && `. ${a.outcome}`}</p>
            )}
          </li>
        ))}
      </ul>
      {canDecide && (
        <button disabled={open > 0} onClick={() => onDecide(Object.fromEntries(pending.map((a) => [a.action_id, choices[a.action_id]])))}>
          {open > 0 ? `Decide on ${open} more` : 'Send decisions'}
        </button>
      )}
      {run.answer && (
        <>
          <h3>The agent's answer</h3>
          <p className="answer">{run.answer.replaceAll('**', '')}</p>
        </>
      )}
    </div>
  )
}
