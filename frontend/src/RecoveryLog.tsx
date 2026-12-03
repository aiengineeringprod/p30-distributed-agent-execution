import { useEffect, useState } from "react";
import { ShieldAlert } from "lucide-react";
import { ApiError, callApi } from "./api";
import { recoveryLabel, recoveryTone } from "./logic";
import type { Recovery } from "./types";

export default function RecoveryLog({ apiKey }: { apiKey: string }) {
  const [items, setItems] = useState<Recovery[]>([]);
  const [error, setError] = useState("");

  useEffect(() => {
    let alive = true;
    const load = () => callApi<Recovery[]>("/api/v1/runtime/recoveries?limit=50", apiKey)
      .then((next) => { if (alive) { setItems(next); setError(""); } })
      .catch((caught: unknown) => { if (alive) setError(caught instanceof ApiError ? caught.message : "Recovery log unavailable"); });
    void load();
    const timer = window.setInterval(() => void load(), 2000);
    return () => { alive = false; window.clearInterval(timer); };
  }, [apiKey]);

  return (
    <section className="fade-in">
      <div className="section-heading">
        <span className="eyebrow">WORKSPACE / RECOVERY</span>
        <h1>Recovery Log</h1>
        <p>Every decision the sweeper or a retry made, with the reason. Platform-wide worker deaths appear for every tenant; task recoveries are scoped to your tenant.</p>
      </div>
      {error && <div className="notice" role="alert">{error}</div>}
      <div className="card table-wrap">
        <table aria-label="Recovery decisions">
          <thead><tr><th>When</th><th><ShieldAlert size={14} /> Decision</th><th>Outcome</th><th>Task</th><th>Worker</th><th>Reason</th></tr></thead>
          <tbody>
            {items.map((item) => (
              <tr key={item.id}>
                <td>{new Date(item.at).toLocaleTimeString()}</td>
                <td><span className={`tone tone-${recoveryTone(item.kind)}`}>{recoveryLabel(item.kind)}</span></td>
                <td>{item.outcome}</td>
                <td><code>{item.task_id ? item.task_id.slice(0, 8) : "-"}</code></td>
                <td>{item.worker_id ?? "-"}</td>
                <td>{String(item.detail.reason ?? item.detail.error_code ?? "-")}</td>
              </tr>
            ))}
            {items.length === 0 && <tr><td colSpan={6} className="muted-note">No recovery decisions yet. Kill a worker during a long task to see one.</td></tr>}
          </tbody>
        </table>
      </div>
    </section>
  );
}
