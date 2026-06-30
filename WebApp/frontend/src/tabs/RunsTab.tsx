import { useEffect, useRef, useState } from "react";
import { api, RunInfo } from "../api";
import { Store } from "../App";

export default function RunsTab({ store }: { store: Store }) {
  const [runs, setRuns] = useState<RunInfo[]>([]);
  const [selected, setSelected] = useState<string | null>(store.activeRunId);
  const [lines, setLines] = useState<string[]>([]);
  const [status, setStatus] = useState<string>("");
  const wsRef = useRef<WebSocket | null>(null);
  const consoleRef = useRef<HTMLDivElement>(null);

  // Poll run list.
  useEffect(() => {
    const load = () => api.listRuns().then((r) => setRuns(r.runs)).catch(() => {});
    load();
    const t = setInterval(load, 2500);
    return () => clearInterval(t);
  }, []);

  // Connect WebSocket when selection changes.
  useEffect(() => {
    const id = selected || store.activeRunId;
    if (!id) return;
    setSelected(id);
    setLines([]);
    setStatus("running");
    wsRef.current?.close();
    const ws = new WebSocket(api.logsWsUrl(id));
    wsRef.current = ws;
    ws.onmessage = (ev) => {
      const msg = JSON.parse(ev.data);
      if (msg.type === "log") {
        setLines((prev) => [...prev, msg.line]);
      } else if (msg.type === "status") {
        setStatus(msg.status);
      } else if (msg.type === "error") {
        setLines((prev) => [...prev, `[error] ${msg.message}`]);
        setStatus("error");
      }
    };
    ws.onerror = () => setStatus("error");
    return () => ws.close();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selected, store.activeRunId]);

  useEffect(() => {
    if (consoleRef.current) consoleRef.current.scrollTop = consoleRef.current.scrollHeight;
  }, [lines]);

  const fmtTime = (t: number) => new Date(t * 1000).toLocaleTimeString();

  return (
    <div className="results-wrap" style={{ display: "grid", gridTemplateColumns: "320px 1fr", gap: 18 }}>
      <div>
        <h2 style={{ marginTop: 0 }}>Runs</h2>
        {runs.length === 0 && <div className="muted">No runs yet. Start one from Configure.</div>}
        {runs.map((r) => (
          <div
            key={r.id}
            className={`runlist-item ${selected === r.id ? "active" : ""}`}
            onClick={() => {
              setSelected(r.id);
              if (r.kind === "validate") {
                store.setActiveValidateRunId(r.id);
              } else {
                store.setActiveRunId(r.id);
              }
            }}
          >
            <span className={`statusdot ${r.status}`} />
            <div style={{ flex: 1 }}>
              <div className="mono">{r.id}</div>
              <div className="muted" style={{ fontSize: 11 }}>
                {r.kind} &middot; {fmtTime(r.created_at)}
              </div>
            </div>
          </div>
        ))}
      </div>

      <div>
        <div className="row-flex" style={{ justifyContent: "space-between" }}>
          <h2 style={{ marginTop: 0 }}>
            <span className={`statusdot ${status || "running"}`} />
            Live Log {selected && <span className="mono muted">({selected})</span>}
          </h2>
          {status === "done" && (
            <button className="btn primary" onClick={() => store.goTab("results")}>
              View Results &rarr;
            </button>
          )}
        </div>
        <div className="console" ref={consoleRef}>
          {lines.map((l, i) => (
            <div
              key={i}
              className={
                l.startsWith("$") ? "cmd" : l.startsWith("[exit 0]") ? "exit-ok" : l.startsWith("[exit") ? "exit-err" : ""
              }
            >
              {l}
            </div>
          ))}
          {!lines.length && <span className="muted">Waiting for output…</span>}
        </div>
      </div>
    </div>
  );
}
