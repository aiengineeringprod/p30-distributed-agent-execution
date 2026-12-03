import { ArrowRight, BookOpen, CheckCircle2, Code2, Layers, ShieldCheck } from "lucide-react";
import { glossary, tools } from "./knowledge-data";

export const sourceModules = [
  "contracts", "lifecycle", "policy", "rows", "enqueue", "claim", "heartbeat", "record_step", "external",
  "complete", "recover", "executor", "sweeper", "pipeline", "main",
] as const;

const moduleCaptions: Record<string, string> = {
  contracts: "Versioned Pydantic contracts. Extra fields are forbidden and tenant identity is never accepted from the body.",
  lifecycle: "The task state machine. Every status write is checked against an explicit edge list first.",
  policy: "Deny-by-default role grants, deterministic backoff, and the budget rule for each step.",
  rows: "The shared column list and the public task view, which exposes the plan rather than the stored payload.",
  enqueue: "Accepts a task. An idempotent insert keyed by tenant and Idempotency-Key, with a body fingerprint for conflicts.",
  claim: "Claims the next task with FOR UPDATE SKIP LOCKED and sets the lease in the same UPDATE.",
  heartbeat: "Registers workers, refreshes their liveness, and renews leases. Renewal is fenced on lease_owner.",
  record_step: "The step commit. Fence, step row, ledger effect and progress advance in one transaction.",
  external: "The notify step's external call: mark intent, call the remote system, and only then acknowledge.",
  complete: "The fenced terminal transition for a task, with its completion effect written exactly once.",
  recover: "Dead-worker detection and the pure decision that chooses what happens to each orphaned task.",
  executor: "The worker role. Claims, runs steps under a heartbeat, resumes from steps_done, and stops on lost leases.",
  sweeper: "The recovery role. Marks dead workers and reclaims their tasks using SKIP LOCKED.",
  pipeline: "The job allowlist entry: a fixed plan of compute steps, an optional notify step, and the ledger keys.",
  main: "FastAPI routes, the error envelope, authentication wiring, tenant masking and the Runtime Map read models.",
};

export function Architecture() {
  const steps = [
    ["01", "Accept", "Idempotent insert, budget checked"],
    ["02", "Claim", "SKIP LOCKED, lease in one write"],
    ["03", "Run", "Heartbeat, step by step"],
    ["04", "Commit", "Fenced step row and ledger effect"],
    ["05", "Recover", "Sweeper decides on dead workers"],
  ];
  return (
    <div className="architecture" aria-label="Task flows from acceptance through claim, run, commit and recovery">
      {steps.map(([number, title, caption], index) => (
        <div className="arch-pair" key={number}>
          <div className={`arch-node node-${index}`}><span>{number}</span><strong>{title}</strong><small>{caption}</small></div>
          {index < steps.length - 1 && <ArrowRight className="flow-arrow" size={18} />}
        </div>
      ))}
    </div>
  );
}

export function LeaseCycle() {
  const stages = ["Claim", "Heartbeat", "Commit step", "Finish or lapse"];
  return (
    <figure className="lease-cycle card" aria-label="Lease cycle: claim, heartbeat, commit a step, then finish or lapse">
      <svg viewBox="0 0 760 180" role="img" aria-labelledby="lease-title">
        <title id="lease-title">A lease is claimed, renewed by heartbeat while steps commit, then finished or left to lapse for recovery</title>
        <path className="flow-track" d="M90 90 H670" />
        <circle className="lease-token" r="9" cx="90" cy="90">
          <animate attributeName="cx" values="90;670" dur="6s" repeatCount="indefinite" />
        </circle>
        {stages.map((label, index) => {
          const x = 90 + index * 193;
          return (
            <g key={label}>
              <rect x={x - 66} y={62} width={132} height={48} rx={10} className={index === 3 ? "node-back" : "node-step"} />
              <text x={x} y={91} textAnchor="middle" className="svg-label">{label}</text>
            </g>
          );
        })}
        <path className="flow-return" d="M670 120 C670 170 90 170 90 120" />
        <text x={380} y={170} textAnchor="middle" className="svg-caption">a lapsed lease is reclaimed by the sweeper, never silently taken</text>
      </svg>
      <figcaption>The token moves with the lease. Renewal runs three times per lease window, so one slow beat does not lose a healthy claim.</figcaption>
    </figure>
  );
}

export function RecoveryDecision() {
  const steps = ["Cancel asked?", "Remote call maybe?", "Deadline passed?", "Attempts left?"];
  const outcomes = ["cancelled", "unknown_outcome", "deadline_exceeded", "queued / failed"];
  return (
    <figure className="retry-flow card" aria-label="Recovery decision for an orphaned task">
      <svg viewBox="0 0 760 210" role="img" aria-labelledby="recovery-title">
        <title id="recovery-title">An orphaned task is checked for a cancel, a possible remote effect, its deadline and its attempts, in that order</title>
        {steps.map((label, index) => {
          const x = 90 + index * 190;
          return (
            <g key={label}>
              <rect x={x - 70} y={30} width={140} height={46} rx={10} className="node-step" />
              <text x={x} y={58} textAnchor="middle" className="svg-label">{label}</text>
              <path className="flow-track" d={`M${x + 70} 53 H${x + 120}`} />
            </g>
          );
        })}
        {outcomes.map((label, index) => {
          const x = 90 + index * 190;
          return (
            <g key={label}>
              <rect x={x - 70} y={130} width={140} height={46} rx={10} className={index === 0 ? "node-back" : "node-step"} />
              <text x={x} y={158} textAnchor="middle" className="svg-label">{label}</text>
            </g>
          );
        })}
        <text x={380} y={204} textAnchor="middle" className="svg-caption">a possible remote effect is never retried, so the order of the first two checks matters</text>
      </svg>
      <figcaption>Each orphan gets exactly one decision, written as a recovery event and an audit record in the same transaction.</figcaption>
    </figure>
  );
}

export function LedgerFigure() {
  return (
    <figure className="card fairness" aria-label="A step commit is atomic: either the step and its effect both exist, or neither does">
      <svg viewBox="0 0 760 150" role="img" aria-labelledby="ledger-title">
        <title id="ledger-title">A crash before commit leaves no trace and the step runs again; a crash after commit skips the step</title>
        <g>
          <rect x={20} y={30} width={200} height={50} rx={10} className="node-step" />
          <text x={120} y={60} textAnchor="middle" className="svg-label">Run step 1</text>
          <rect x={280} y={30} width={220} height={50} rx={10} className="node-step" />
          <text x={390} y={60} textAnchor="middle" className="svg-label">Commit row + effect</text>
          <rect x={560} y={30} width={180} height={50} rx={10} className="node-back" />
          <text x={650} y={60} textAnchor="middle" className="svg-label">Resume at step 2</text>
          <path className="flow-track" d="M220 55 H280" />
          <path className="flow-track" d="M500 55 H560" />
        </g>
        <text x={380} y={120} textAnchor="middle" className="svg-caption">Crash before the commit: nothing was written, so the step runs again and is recorded once.</text>
      </svg>
      <figcaption>The step row and its effect share one transaction, and the effect key is unique. A replay can run the work twice, but it can write the effect only once.</figcaption>
    </figure>
  );
}

export default function Knowledge({ page, module, setModule, source }: {
  page: string; module: string; setModule: (module: string) => void; source: string;
}) {
  return (
    <section className="fade-in">
      <div className="section-heading">
        <span className="eyebrow">KNOWLEDGE BASE / P30</span>
        <h1>{page}</h1>
        <p>How tasks are claimed, leased, committed and recovered when several worker processes share one PostgreSQL queue.</p>
      </div>
      {page === "About this Project" && (
        <>
          <article className="hero knowledge-hero">
            <div>
              <span className="pill">PRD P30 / DISTRIBUTED EXECUTION</span>
              <h2>Many processes.<br />One queue.<br />Each step counted once.</h2>
              <p>Submit a pipeline, watch workers claim it with SKIP LOCKED, and kill one of them mid-task from the test suite. The sweeper recovers the work, and the ledger shows that it still completed exactly once.</p>
            </div>
            <ShieldCheck size={100} strokeWidth={1} />
          </article>
          <Architecture />
          <LeaseCycle />
          <LedgerFigure />
          <RecoveryDecision />
          <div className="knowledge-grid">
            <article className="card"><BookOpen className="teal" /><h2>Claims are one write</h2>
              <p>A worker takes a task with a single UPDATE over a SKIP LOCKED selection. Two workers cannot both win the row, and neither waits behind the other.</p></article>
            <article className="card"><Layers className="teal" /><h2>Fences protect the ledger</h2>
              <p>Every step commit and completion checks the current lease owner in the same transaction. A reclaimed worker's late writes match nothing.</p></article>
            <article className="card"><ShieldCheck className="teal" /><h2>Unknown is a valid answer</h2>
              <p>If a notify step may have reached a remote system and its acknowledgement is lost, the task ends as unknown_outcome. The runtime does not guess and does not retry.</p></article>
            <article className="card"><CheckCircle2 className="teal" /><h2>Honest measurements</h2>
              <p>Latency and counts come from recorded timestamps in PostgreSQL. The pipeline steps are deterministic sleeps, so the numbers describe the runtime, not a model.</p></article>
          </div>
        </>
      )}
      {page === "Term Glossary" && (
        <div className="glossary-grid">
          {glossary.map(([term, definition], index) => (
            <article className="card" key={term}>
              <span className="term-number">{String(index + 1).padStart(2, "0")}</span>
              <h2>{term}</h2>
              <p>{definition}</p>
            </article>
          ))}
        </div>
      )}
      {page === "Tools & Frameworks" && (
        <div className="tools-grid">
          {tools.map(([name, description, tag]) => (
            <article className="card tool-card" key={name}>
              <span className="tag">{tag}</span>
              <Layers size={24} className="teal" />
              <h2>{name}</h2>
              <p>{description}</p>
            </article>
          ))}
        </div>
      )}
      {page === "Code Explained" && (
        <>
          <div className="card code-intro">
            <Code2 className="teal" />
            <div>
              <h2>Read the code that is actually running</h2>
              <p>These are allowlisted modules, read from the API container. Configuration, keys and environment files are never exposed.</p>
            </div>
          </div>
          <div className="tabs" role="tablist" aria-label="Source modules">
            {sourceModules.map((name) => (
              <button key={name} className={module === name ? "selected" : ""} onClick={() => setModule(name)}>{name}.py</button>
            ))}
          </div>
          <div className="code-caption">{moduleCaptions[module]}</div>
          <pre className="source-code"><code>{source || "Connect to the API to load source."}</code></pre>
        </>
      )}
    </section>
  );
}
