import { useEffect, useState } from "react";
import type { ReactNode } from "react";
import { Activity, Database, Layers, ShieldAlert } from "lucide-react";
import { ApiError, callApi } from "./api";
import {
  isFresh, progressFraction, recentFirst, recoveryLabel, recoveryTone, ringPositions, sortWorkers,
  workerLabel, workerTone,
} from "./logic";
import type { Snapshot, Worker } from "./types";

export const POLL_MS = 1500;
const CENTER = { x: 400, y: 215 };
const RADIUS = 118;
const QUEUE_BOX = { x: 28, y: 150, width: 130, height: 130 };

function shortId(value: string | null | undefined): string {
  if (!value) return "-";
  return value.length > 10 ? `${value.slice(0, 8)}...` : value;
}

function reducedMotion(): boolean {
  return typeof window !== "undefined" && typeof window.matchMedia === "function"
    && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

export default function RuntimeMap({ apiKey }: { apiKey: string }) {
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let alive = true;
    const load = () => callApi<Snapshot>("/api/v1/runtime/snapshot", apiKey)
      .then((next) => { if (alive) { setSnapshot(next); setError(""); } })
      .catch((caught: unknown) => {
        if (alive) setError(caught instanceof ApiError ? caught.message : "Snapshot unavailable");
      });
    void load();
    const timer = window.setInterval(() => void load(), POLL_MS);
    return () => { alive = false; window.clearInterval(timer); };
  }, [apiKey]);

  if (!snapshot) {
    return (
      <section className="fade-in">
        <Header />
        {error ? <div className="notice" role="alert">{error}</div> : <p className="muted-note">Loading the runtime...</p>}
      </section>
    );
  }

  const executors = sortWorkers(snapshot.workers.filter((w) => w.role === "executor"));
  const sweepers = snapshot.workers.filter((w) => w.role === "sweeper");
  const points = ringPositions(executors.length, CENTER.x, CENTER.y, RADIUS);
  const fresh = snapshot.workers.filter((w) => w.state !== "dead" && w.state !== "stopped" && isFresh(w.heartbeat_age_ms)).length;
  const motion = !reducedMotion();
  const queueTokens = snapshot.queued.slice(0, 6);

  return (
    <section className="fade-in">
      <Header />
      {error && <div className="notice" role="alert">{error}</div>}
      <div className="metric-row">
        <Metric icon={<Database size={18} />} label="Queue depth" value={snapshot.queue_depth} />
        <Metric icon={<Activity size={18} />} label="In flight" value={snapshot.in_flight_count} />
        <Metric icon={<Layers size={18} />} label="Workers alive" value={fresh} />
        <Metric icon={<ShieldAlert size={18} />} label="Recovery events" value={snapshot.recoveries.length} />
      </div>

      <figure className="card runtime-map" aria-label="Animated map of workers, queue and in-flight tasks">
        <svg viewBox="0 0 800 430" role="img" aria-label="Animated map of workers, queue and in-flight tasks">
          <title id="map-title">Queued tasks wait on the left. Executors around the ring hold leases; busy ones pulse. The sweeper sits top right and recovers dead workers.</title>
          <rect className="queue-box" x={QUEUE_BOX.x} y={QUEUE_BOX.y} width={QUEUE_BOX.width} height={QUEUE_BOX.height} rx={14} />
          <text className="svg-label" x={QUEUE_BOX.x + QUEUE_BOX.width / 2} y={QUEUE_BOX.y - 14} textAnchor="middle">QUEUE</text>
          <text className="queue-number" x={QUEUE_BOX.x + QUEUE_BOX.width / 2} y={QUEUE_BOX.y + 56} textAnchor="middle">{snapshot.queue_depth}</text>
          <text className="svg-caption" x={QUEUE_BOX.x + QUEUE_BOX.width / 2} y={QUEUE_BOX.y + 76} textAnchor="middle">waiting</text>
          {queueTokens.map((item, index) => (
            <circle key={`chip-${item.task_id}`} className="queue-dot" cx={QUEUE_BOX.x + 22 + index * 16} cy={QUEUE_BOX.y + 110} r={5} />
          ))}

          <circle className="ring-track" cx={CENTER.x} cy={CENTER.y} r={RADIUS} />
          {executors.map((worker, index) => {
            const point = points[index];
            const busy = worker.state === "busy";
            const dead = worker.state === "dead";
            return (
              <g key={worker.worker_id} className={`worker-node ${worker.state}`} data-testid={`worker-${worker.worker_id}`}>
                {busy && <circle className="pulse-ring" cx={point.x} cy={point.y} r={44} />}
                <circle className={`node-disc ${worker.state}`} cx={point.x} cy={point.y} r={34}
                  strokeDasharray={dead ? "5 4" : undefined} />
                <text className="svg-label" x={point.x} y={point.y - 2} textAnchor="middle">{worker.worker_id.replace("exec-", "").replace("worker-", "")}</text>
                <text className="svg-caption" x={point.x} y={point.y + 14} textAnchor="middle">{worker.state}</text>
                {busy && motion && queueTokens.length > 0 && (
                  <circle className="token" r={6}>
                    <animateMotion dur={`${2.2 + index * 0.4}s`} repeatCount="indefinite"
                      path={`M${QUEUE_BOX.x + QUEUE_BOX.width} ${QUEUE_BOX.y + 65} L${point.x} ${point.y}`} />
                  </circle>
                )}
              </g>
            );
          })}

          {sweepers.map((worker) => (
            <g key={worker.worker_id} className={`worker-node sweeper ${worker.state}`} data-testid={`worker-${worker.worker_id}`}>
              <rect className={`sweeper-box ${worker.state}`} x={600} y={24} width={170} height={66} rx={12} />
              <text className="svg-label" x={685} y={50} textAnchor="middle">Sweeper</text>
              <text className="svg-caption" x={685} y={70} textAnchor="middle">{workerLabel(worker.state as Worker["state"])}</text>
            </g>
          ))}
          <text className="svg-caption" x={CENTER.x} y={CENTER.y + 4} textAnchor="middle">lease ring</text>
        </svg>
        <figcaption>Each node is a worker process from the database. Busy nodes pulse while they hold a lease. A node that goes dead keeps its dashed outline until the sweeper has recovered its work.</figcaption>
      </figure>

      <div className="map-columns">
        <article className="card">
          <h2>Workers</h2>
          <ul className="plain-list" aria-label="Worker states">
            {executors.concat(sweepers).map((worker) => (
              <li key={worker.worker_id}>
                <span className={`tone tone-${workerTone(worker.state)}`}>{worker.state}</span>
                <strong>{worker.worker_id}</strong>
                <small>{worker.role} / completed {worker.completed_count} / recovered {worker.recovered_count} / heartbeat {Math.round(worker.heartbeat_age_ms)} ms</small>
              </li>
            ))}
          </ul>
        </article>
        <article className="card">
          <h2>In-flight tasks</h2>
          {snapshot.in_flight.length === 0 && <p className="muted-note">No task is leased to a worker for this tenant right now.</p>}
          <ul className="plain-list" aria-label="In-flight tasks">
            {snapshot.in_flight.map((task) => (
              <li key={task.task_id}>
                <span className="tone tone-info">{task.status}</span>
                <strong>{shortId(task.task_id)}</strong>
                <div className="progress" role="progressbar" aria-valuemin={0} aria-valuemax={task.steps_total}
                  aria-valuenow={task.steps_done} aria-label={`Steps committed for ${shortId(task.task_id)}`}>
                  <span style={{ width: `${progressFraction(task.steps_done, task.steps_total) * 100}%` }} />
                </div>
                <small>{task.steps_done}/{task.steps_total} steps / attempt {task.attempt} / lease {shortId(task.lease_owner)}</small>
              </li>
            ))}
          </ul>
        </article>
      </div>

      <article className="card">
        <h2>Recovery events</h2>
        <p className="muted-note">Newest first. A dead worker, a reclaimed lease, a retry or an unknown outcome appears here with its reason.</p>
        <ol className="recovery-list" aria-label="Recovery events">
          {recentFirst(snapshot.recoveries, 8).map((event) => (
            <li key={event.id} className={`recovery-item tone-${recoveryTone(event.kind)}`}>
              <strong>{recoveryLabel(event.kind)}</strong>
              <small>{shortId(event.task_id)} / {event.worker_id ?? "platform"} / {String(event.detail.reason ?? event.outcome)}</small>
            </li>
          ))}
          {snapshot.recoveries.length === 0 && <li className="muted-note">No recovery has been needed yet.</li>}
        </ol>
      </article>
    </section>
  );
}

function Header() {
  return (
    <div className="section-heading">
      <span className="eyebrow">WORKSPACE / RUNTIME</span>
      <h1>Runtime Map</h1>
      <p>Live workers, the queue, leased tasks and recovery decisions. Refreshes every 1.5 seconds from the database.</p>
    </div>
  );
}

function Metric({ icon, label, value }: { icon: ReactNode; label: string; value: number }) {
  return (
    <div className="card metric">
      <span className="teal">{icon}</span>
      <div><strong>{value}</strong><small>{label}</small></div>
    </div>
  );
}
