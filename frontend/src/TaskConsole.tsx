import { useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";
import { Send, XCircle } from "lucide-react";
import { ApiError, callApi, newIdempotencyKey } from "./api";
import { buildSubmission, canCancel, defaultForm, progressFraction, statusTone, stepsTotal } from "./logic";
import type { JobForm } from "./logic";
import type { Task, TaskEvent, TaskStep } from "./types";

export default function TaskConsole({ apiKey, canWrite }: { apiKey: string; canWrite: boolean }) {
  const [form, setForm] = useState<JobForm>(defaultForm);
  const [tasks, setTasks] = useState<Task[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [steps, setSteps] = useState<TaskStep[]>([]);
  const [events, setEvents] = useState<TaskEvent[]>([]);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  const refresh = useCallback(() => {
    return callApi<Task[]>("/api/v1/tasks?limit=20", apiKey)
      .then(setTasks)
      .catch((caught: unknown) => setError(caught instanceof ApiError ? caught.message : "Tasks unavailable"));
  }, [apiKey]);

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => void refresh(), 2000);
    return () => window.clearInterval(timer);
  }, [refresh]);

  useEffect(() => {
    if (!selected) return;
    const load = () => Promise.all([
      callApi<TaskStep[]>(`/api/v1/tasks/${selected}/steps`, apiKey),
      callApi<TaskEvent[]>(`/api/v1/tasks/${selected}/events`, apiKey),
    ]).then(([nextSteps, nextEvents]) => { setSteps(nextSteps); setEvents(nextEvents); })
      .catch(() => undefined);
    void load();
    const timer = window.setInterval(() => void load(), 1500);
    return () => window.clearInterval(timer);
  }, [apiKey, selected]);

  const update = <K extends keyof JobForm>(key: K, value: JobForm[K]) => setForm({ ...form, [key]: value });

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setError("");
    setMessage("");
    let body: ReturnType<typeof buildSubmission>;
    try {
      body = buildSubmission(form);
    } catch (caught) {
      setError(caught instanceof RangeError ? caught.message : "Check the form values");
      return;
    }
    try {
      const task = await callApi<Task>("/api/v1/tasks", apiKey, {
        method: "POST", body, idempotencyKey: newIdempotencyKey("console"),
      });
      setMessage(`Queued ${task.id.slice(0, 8)} with ${stepsTotal(form)} steps`);
      setSelected(task.id);
      void refresh();
    } catch (caught) {
      setError(caught instanceof ApiError ? `${caught.code}: ${caught.message}` : "Submission failed");
    }
  };

  const cancel = async (task: Task) => {
    setError("");
    try {
      const updated = await callApi<Task>(`/api/v1/tasks/${task.id}/cancel`, apiKey, { method: "POST" });
      setMessage(`Task ${task.id.slice(0, 8)} is now ${updated.status}`);
      void refresh();
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "Cancel failed");
    }
  };

  return (
    <section className="fade-in">
      <div className="section-heading">
        <span className="eyebrow">WORKSPACE / TASKS</span>
        <h1>Task Console</h1>
        <p>Submit a pipeline with fixed steps. Operators can submit and cancel. Viewers see the same read models without the controls.</p>
      </div>
      {!canWrite && <div className="notice" role="note">This key is a viewer. Submission and cancel are disabled.</div>}
      {error && <div className="notice" role="alert">{error}</div>}
      {message && <div className="notice success" role="status">{message}</div>}

      <form className="card submit-form" onSubmit={submit} aria-label="Submit a pipeline">
        <label>Purpose
          <input value={form.purpose} disabled={!canWrite} maxLength={200} onChange={(e) => update("purpose", e.target.value)} />
        </label>
        <div className="form-grid">
          <label>Steps (1-6)
            <input type="number" min={1} max={6} value={form.steps} disabled={!canWrite} onChange={(e) => update("steps", Number(e.target.value))} />
          </label>
          <label>Step time, ms
            <input type="number" min={50} max={2000} value={form.step_ms} disabled={!canWrite} onChange={(e) => update("step_ms", Number(e.target.value))} />
          </label>
          <label>Transient failures on step 0
            <select value={form.transient_failures} disabled={!canWrite} onChange={(e) => update("transient_failures", Number(e.target.value))}>
              <option value={0}>0</option>
              <option value={1}>1</option>
              <option value={2}>2</option>
            </select>
          </label>
          <label>Budget units
            <input type="number" min={1} max={100} value={form.budget_units} disabled={!canWrite} onChange={(e) => update("budget_units", Number(e.target.value))} />
          </label>
          <label>Max attempts
            <input type="number" min={1} max={5} value={form.max_attempts} disabled={!canWrite} onChange={(e) => update("max_attempts", Number(e.target.value))} />
          </label>
          <label>Deadline, ms
            <input type="number" min={500} max={120000} value={form.deadline_ms} disabled={!canWrite} onChange={(e) => update("deadline_ms", Number(e.target.value))} />
          </label>
        </div>
        <div className="check-row">
          <label><input type="checkbox" checked={form.notify} disabled={!canWrite} onChange={(e) => update("notify", e.target.checked)} /> Add a notify step (external effect)</label>
          <label><input type="checkbox" checked={form.drop_ack} disabled={!canWrite || !form.notify}
            onChange={(e) => update("drop_ack", e.target.checked)} /> Drop the notify acknowledgement (fault test)</label>
        </div>
        <button className="primary" type="submit" disabled={!canWrite}><Send size={15} /> Submit pipeline</button>
      </form>

      <div className="card table-wrap">
        <table aria-label="Tasks for this tenant">
          <thead><tr><th>Task</th><th>Purpose</th><th>Status</th><th>Progress</th><th>Attempt</th><th /></tr></thead>
          <tbody>
            {tasks.map((task) => (
              <tr key={task.id} className={selected === task.id ? "selected-row" : ""}>
                <td><button className="link-button" onClick={() => setSelected(task.id)}>{task.id.slice(0, 8)}</button></td>
                <td>{task.purpose}</td>
                <td><span className={`tone tone-${statusTone(task.status)}`}>{task.status}</span></td>
                <td>
                  <div className="progress small" role="progressbar" aria-valuemin={0} aria-valuemax={task.steps_total}
                    aria-valuenow={task.steps_done} aria-label={`Progress for ${task.id.slice(0, 8)}`}>
                    <span style={{ width: `${progressFraction(task.steps_done, task.steps_total) * 100}%` }} />
                  </div>
                  <small>{task.steps_done}/{task.steps_total}</small>
                </td>
                <td>{task.attempt}/{task.max_attempts}</td>
                <td>
                  {canWrite && canCancel(task) && (
                    <button className="secondary small-button" onClick={() => void cancel(task)}><XCircle size={14} /> Cancel</button>
                  )}
                </td>
              </tr>
            ))}
            {tasks.length === 0 && <tr><td colSpan={6} className="muted-note">No tasks yet. Submit one above.</td></tr>}
          </tbody>
        </table>
      </div>

      {selected && (
        <div className="detail-grid">
          <article className="card">
            <h2>Committed steps</h2>
            <p className="muted-note">One row per step. A step appears once even when its task was retried or recovered.</p>
            <ol className="timeline" aria-label="Committed steps">
              {steps.map((step) => (
                <li key={step.step_index}><strong>Step {step.step_index + 1} ({step.kind})</strong><small>worker {step.worker_id} / attempt {step.attempt}</small></li>
              ))}
              {steps.length === 0 && <li className="muted-note">No step has committed yet.</li>}
            </ol>
          </article>
          <article className="card">
            <h2>Trace events</h2>
            <ol className="timeline" aria-label="Trace events">
              {events.map((event) => (
                <li key={event.id}><strong>{event.span}</strong><small>{event.outcome} / worker {event.worker_id ?? "api"} / attempt {event.attempt}</small></li>
              ))}
            </ol>
          </article>
        </div>
      )}
    </section>
  );
}
