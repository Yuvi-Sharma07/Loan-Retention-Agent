export type Event = {
  log_id: number
  run_id?: string
  actor: 'agent' | 'human' | 'system'
  event: string
  detail: Record<string, any>
  created_at: string
}

export type ActionStatus = 'pending' | 'approved' | 'rejected' | 'executed' | 'failed'

export type Action = {
  action_id: number
  customer_id: number
  offer: string
  cost: number
  reason: string
  status: ActionStatus
  outcome: string | null
}

export type Run = {
  id: string
  goal: string
  budget: number
  status: 'running' | 'waiting' | 'finished' | 'stopped'
  answer: string
  error: string | null
  events: Event[]
  actions: Action[]
}

export type RunListItem = { id: string; goal: string; started_at: string }

type Share = { passed: number; total: number; percent: number } | null

export type EvalSummary = {
  tasks: number
  task_success: Share
  task_success_by_category: Record<string, Share>
  task_success_on_questions_only: Share
  sql_answer_accuracy: Share
  right_tool_choice: Share
  policy_violations_saved: number
  policy_attempts_blocked_by_code: number
  median_seconds: number
  average_cost_usd: number
  failed_tasks: Record<string, string[]>
}

export type Evals = {
  systems: Record<string, EvalSummary>
  crash_test: { trials: number; passed: number; kills_that_interrupted_a_run: number; duplicate_actions: number; duplicate_executions: number } | null
}

// True in the static demo: there is no server, only recorded files.
export const isDemo = import.meta.env.VITE_DEMO === 'true'

export async function request<T>(url: string, body?: unknown): Promise<T> {
  const response = await fetch(url, body === undefined ? undefined : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
  if (!response.ok) {
    const problem = await response.json().catch(() => null)
    throw new Error(typeof problem?.detail === 'string' ? problem.detail : `The server answered with error ${response.status}.`)
  }
  return response.json()
}

export const loadEvals = () => request<Evals>(isDemo ? 'demo/evals.json' : '/api/evals')

export const rupees = (amount: number) => `₹${amount.toLocaleString('en-IN', { maximumFractionDigits: 0 })}`
export const time = (iso: string) => new Date(iso).toLocaleTimeString()
