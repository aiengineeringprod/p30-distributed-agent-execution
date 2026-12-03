export interface Question {
  prompt: string;
  options: [string, string, string];
  correct: 0 | 1 | 2;
  explanation: string;
}

export const glossary: Array<[string, string]> = [
  ["Queue", "A PostgreSQL table of tasks in the queued state. Workers take rows from it; nothing else holds work in memory, so a restart loses nothing."],
  ["SKIP LOCKED", "A row-lock option that lets a claim pass over rows another transaction is already claiming. Concurrent workers take different tasks without waiting on each other."],
  ["Lease", "A time-bounded claim on a task, recorded as lease_owner and lease_expires_at. Only the owner may write to the task while the lease is valid."],
  ["Heartbeat", "A periodic write from a live worker. It refreshes the worker row and renews the lease, proving the process is still running the task."],
  ["Fence", "A write condition that checks the current lease owner and an active status. A worker whose lease was reclaimed matches zero rows and cannot overwrite the new owner."],
  ["Idempotency key", "A client-chosen key, scoped to a tenant, that identifies one intended request. A replay returns the original result; the same key with a different body is a conflict."],
  ["Step commit", "The transaction that records a finished step, advances steps_done and writes the ledger effect together, so a crash leaves either all of it or none of it."],
  ["Ledger effect", "A row with a unique key that records one side effect. The unique constraint makes a repeated write a no-op, which gives exactly-once effects inside the database."],
  ["Sweeper", "The recovery role. It marks workers with stale heartbeats as dead and reclaims their tasks, deciding for each one whether to requeue, fail, time out or report an unknown outcome."],
  ["Unknown outcome", "The terminal status for a remote side effect that may have happened when the runtime lost its acknowledgement. The runtime never guesses success and never retries it automatically."],
  ["Backoff", "The wait before a retry, doubling with each attempt and capped. It spaces out retries of transient failures so a struggling dependency is not hammered."],
  ["Deadline", "An absolute time after which a task stops at its next step boundary and ends as deadline_exceeded. It is set when the task is accepted, not when a worker picks it up."],
  ["Budget unit", "One unit charged per step. A plan whose steps exceed its budget is refused before it is queued, and a running task stops when the budget would be exceeded."],
  ["Dead worker", "A worker whose heartbeat has been stale for longer than the dead-after window. Its tasks are recovered; if it wakes later, its fenced writes fail."],
];

export const tools: Array<[string, string, string]> = [
  ["PostgreSQL 16", "The queue, leases, ledger, audit and recovery history live in one database. Row locks and unique keys carry the correctness, not application memory.", "Durable state"],
  ["SQLAlchemy 2 async + asyncpg", "Explicit SQL over an async driver. Each queue operation is one short transaction, so the reader can see exactly where the fence sits.", "Data access"],
  ["FastAPI + Pydantic v2", "Typed contracts with extra fields forbidden. Tenant identity comes from the API key, never from the body, and the OpenAPI document is generated from the same models.", "API"],
  ["Worker processes", "Separate OS processes per worker identity. A SIGKILL is a real crash, and the test suite uses exactly that to prove recovery.", "Execution"],
  ["OpenTelemetry API", "Spans for claim, lease renewal, step commit, finish and recovery. Without an OTLP endpoint they are no-ops, so local runs stay quiet.", "Observability"],
  ["React 19 + Vite 7", "The Runtime Map polls the snapshot read model and animates the worker ring. Motion is disabled for users who prefer reduced motion.", "Frontend"],
  ["Docker Compose + nginx", "Compose runs the database, the API, two executors, a sweeper and the UI. nginx serves the built UI and proxies /api to the backend.", "Runtime"],
];

export const quizzes: Record<string, Question[]> = {
  "Queue & Claims": [
    {
      prompt: "Two workers claim at the same moment and only one ready task exists. What does FOR UPDATE SKIP LOCKED do for the second worker?",
      options: ["It waits until the first worker commits, then claims the same row", "It passes over the locked row and claims a different ready row, or returns nothing", "It fails the request with a conflict error"],
      correct: 1,
      explanation: "SKIP LOCKED never blocks on a row another transaction holds. The second worker takes a different ready task, or gets no task at all.",
    },
    {
      prompt: "In what order does the claim query pick queued tasks?",
      options: ["Creation time only, oldest first", "Priority from high to low, then creation time, then id", "Random order, to spread load across workers"],
      correct: 1,
      explanation: "Priority is applied first, then age, then the id as a deterministic tie-breaker. The index on the queued state supports the same order.",
    },
    {
      prompt: "Why is the claim one statement that also sets the lease?",
      options: ["It saves one network round trip per poll", "The task becomes running and leased in the same write, so no moment exists where it runs without a lease", "The database requires lease columns to be written first"],
      correct: 1,
      explanation: "A running task without a lease could be taken by anyone. Writing both in one UPDATE closes that window.",
    },
    {
      prompt: "A client sends the same Idempotency-Key and the same body twice. What does the second request receive?",
      options: ["A new task with a new id", "The original task with HTTP 200, and no second row is written", "An error asking the client to choose a new key"],
      correct: 1,
      explanation: "The key and body fingerprint identify one request. The replay returns the stored task and the API answers 200 instead of 201.",
    },
    {
      prompt: "The same Idempotency-Key arrives with a different body. Why is that rejected with 409?",
      options: ["Keys are global and can never be reused", "A key identifies one intended request, so a different body means a client bug or a misuse", "Only operators may change a request body"],
      correct: 1,
      explanation: "Accepting a changed body under an old key would silently run different work. The API refuses and names the conflict.",
    },
    {
      prompt: "Why is the budget checked when a task is submitted rather than when a worker starts it?",
      options: ["So the database can compute an average later", "A plan that cannot be paid for should be refused before it takes a queue slot", "Because workers are not allowed to read the budget"],
      correct: 1,
      explanation: "A plan with more steps than budget units can never finish. Refusing it at submission keeps the queue honest and gives the caller a clear 422.",
    },
    {
      prompt: "What does a worker's poll loop do when the claim returns nothing?",
      options: ["It exits so the supervisor restarts it", "It records idle, waits for the poll interval or a stop signal, then tries again", "It claims an expired task from another tenant"],
      correct: 1,
      explanation: "An idle worker stays alive and visible. It sleeps briefly and retries, and it leaves promptly when a shutdown signal arrives.",
    },
  ],
  "Leases & Recovery": [
    {
      prompt: "What is the evidence that a worker still owns a task?",
      options: ["Its process id appears in the logs", "A lease renewal that matches lease_owner and an active status returns a row", "The API has seen a recent request from the worker"],
      correct: 1,
      explanation: "Ownership is a database fact. Renewal only succeeds while the row still names this worker as owner and the task is active.",
    },
    {
      prompt: "A lease renewal returns no row. What should the worker do?",
      options: ["Keep running and let the sweeper report the problem later", "Treat the lease as lost and stop at the next write, since every later fenced write would match no row", "Finish the current step, then stop without writing"],
      correct: 1,
      explanation: "No row means another owner now holds the task. Continuing is pointless because each write is fenced, so the worker stops.",
    },
    {
      prompt: "Why does recovery not happen the instant a worker's process dies?",
      options: ["Heartbeats and lease expiry are the only evidence available, so the sweeper waits for the dead-after window or for the lease to lapse", "The database has to be restarted first", "Task rows stay locked until the operator clears them"],
      correct: 0,
      explanation: "A silent worker might be slow rather than dead. The runtime waits for evidence, and the fence makes a wrong guess safe.",
    },
    {
      prompt: "Why are lease renewals sent more often than the lease lasts?",
      options: ["So one slow or missed renewal does not lose a healthy claim", "To keep the Runtime Map animation smooth", "Because PostgreSQL cannot store intervals longer than one second"],
      correct: 0,
      explanation: "With several renewals per lease window, a single missed beat leaves slack. The claim is lost only when renewals stop for the whole window.",
    },
    {
      prompt: "A worker is marked dead, but it was only slow. What protects the data?",
      options: ["Nothing; the duplicate write is accepted", "The fence: once the lease has moved to another owner, the slow worker's writes match no row", "The sweeper deletes the worker's ledger rows"],
      correct: 1,
      explanation: "Recovery and writes are both guarded by the same owner check. A reclaimed worker cannot write past the new owner.",
    },
    {
      prompt: "A task is orphaned while a cancel request is pending. Which rule applies first?",
      options: ["Retry if attempts remain", "Honour the cancel request, ending the task as cancelled", "Mark it failed to be on the safe side"],
      correct: 1,
      explanation: "The sweeper checks cancellation first. A caller who asked to stop should not have the task retried against their wishes.",
    },
    {
      prompt: "Why can two sweeper processes run at the same time without recovering a task twice?",
      options: ["They take turns according to the clock", "Reclaim selects orphans with FOR UPDATE SKIP LOCKED, so each orphan is handled by one sweeper", "The schema allows only one sweeper"],
      correct: 1,
      explanation: "The locked selection means a second sweeper skips rows the first one is processing. Each orphan is decided once.",
    },
  ],
  "Idempotent Steps": [
    {
      prompt: "What makes a compute step safe to re-run after a crash?",
      options: ["The step is never re-run", "Its step row and ledger effect commit in one transaction with unique keys, so a replay writes nothing new", "The sleep duration is randomised"],
      correct: 1,
      explanation: "Re-running the work is acceptable when the recorded result cannot be duplicated. Unique keys make the second record a no-op.",
    },
    {
      prompt: "The effect key for step 2 includes the step index. Why?",
      options: ["Keys must be shorter than ten characters", "Each step has exactly one effect, and the key makes any repeat insert a no-op", "The interface sorts its rows by key"],
      correct: 1,
      explanation: "A key per step means each step's effect lands once, while the other steps remain independent.",
    },
    {
      prompt: "A worker runs step 1 and crashes before committing it. What happens on recovery?",
      options: ["Step 1 is skipped because it ran", "Step 1 runs again; because nothing was committed, the ledger has no duplicate", "The task fails because the step is ambiguous"],
      correct: 1,
      explanation: "An uncommitted step left no trace. Recovery starts from the last committed point, so the step is redone and recorded once.",
    },
    {
      prompt: "The task has committed steps 0 and 1. Where does the next worker resume?",
      options: ["At step 0, to be safe", "At steps_done, which each commit advances with GREATEST so it never moves backwards", "At a random step"],
      correct: 1,
      explanation: "steps_done is the resume point. GREATEST stops a late, stale write from moving it back.",
    },
    {
      prompt: "Why does the final completion write also carry a ledger effect key?",
      options: ["To mark the task as billed", "So a task completes exactly once, even if two attempts both reach the final write", "Because completion is an external call"],
      correct: 1,
      explanation: "The completion effect is unique per task. Duplicate completion attempts cannot record a second one.",
    },
    {
      prompt: "A transient failure happens on the first attempt. What is kept for the retry?",
      options: ["Nothing; the task starts from scratch", "The committed steps and the attempt count, so the retry resumes", "Only the lease, which is reset"],
      correct: 1,
      explanation: "Retries resume rather than restart. Committed steps stay committed, and the attempt count drives backoff and the attempt limit.",
    },
    {
      prompt: "Why is the budget checked against the step index rather than the attempt count?",
      options: ["Retries cost nothing and attempts are never counted", "A retried step should not be charged twice, so the check follows the step being run", "The budget is only checked at submission"],
      correct: 1,
      explanation: "Budget guards the planned work. Retrying step 0 does not spend a second unit for the same step.",
    },
  ],
  "Unknown Outcomes & Operations": [
    {
      prompt: "A notify step may have reached a remote system, but the acknowledgement was lost. What status does the runtime record?",
      options: ["succeeded, because the call was sent", "unknown_outcome, which is never retried automatically", "failed, so it is retried with backoff"],
      correct: 1,
      explanation: "The remote outcome is genuinely unknown. Retrying could duplicate a real-world action, so the runtime records the uncertainty instead.",
    },
    {
      prompt: "What does the external_pending flag record?",
      options: ["That the task has been billed", "That a remote call may have happened, so a sweeper can tell unknown outcomes from clean retries", "That the queue is paused"],
      correct: 1,
      explanation: "The flag is set before the remote call. If the worker disappears with it still set, recovery knows an effect might exist.",
    },
    {
      prompt: "What does the remote system's idempotency key achieve?",
      options: ["It lets the runtime skip the remote call on retries", "It keeps the remote system single-delivery even if a later attempt sends the same request", "It encrypts the payload"],
      correct: 1,
      explanation: "The remote side stores the key once. Repeated sends are absorbed there, which is what makes a reconciliation path possible later.",
    },
    {
      prompt: "On the Runtime Map, what shows that a worker has died?",
      options: ["Its heartbeat age passes the dead-after window and the node turns red", "The number of log lines it has written", "The browser's network status"],
      correct: 0,
      explanation: "The API reports the worker state from the heartbeat. A stale heartbeat is what the sweeper acts on, so the map shows the same evidence.",
    },
    {
      prompt: "Which Prometheus series counts recovery decisions?",
      options: ["p30_recovery_events_total", "p30_queue_depth", "p30_tasks"],
      correct: 0,
      explanation: "p30_recovery_events_total counts rows in the recovery history. p30_queue_depth counts waiting work, and p30_tasks counts tasks by status.",
    },
    {
      prompt: "Why does the API answer 404 rather than 403 for another tenant's task?",
      options: ["403 is not part of the error taxonomy", "A 403 would reveal that a task with that id exists in another tenant", "Cancel is always allowed, so 403 is never returned"],
      correct: 1,
      explanation: "Answering 404 hides the existence of other tenants' records. Authorization still happens at the final lookup.",
    },
    {
      prompt: "Why are queued cancellations immediate while running cancellations are cooperative?",
      options: ["A queued task has no lease, so nothing is executing; a running task stops at its next step boundary", "A running task cannot be stopped at all", "Every cancellation is immediate"],
      correct: 0,
      explanation: "Nothing executes a queued task, so it can be cancelled at once. A running task keeps its lease and checks the request between steps, which keeps each step atomic.",
    },
  ],
};
