import { useEffect, useState } from "react";
import { api } from "../api";
import { Store } from "../App";
import Gantt from "../components/Gantt";
import ValidationPanel from "../components/ValidationPanel";

function Card({ label, value, unit }: { label: string; value: any; unit?: string }) {
  return (
    <div className="card">
      <div className="label">{label}</div>
      <div className="value">
        {value}
        {unit && <span className="unit"> {unit}</span>}
      </div>
    </div>
  );
}

function fmt(n: any, digits = 2): string {
  if (n === null || n === undefined) return "—";
  const v = Number(n);
  if (Number.isNaN(v)) return String(n);
  if (Math.abs(v) >= 1e6) return (v / 1e6).toFixed(digits);
  return v.toFixed(digits);
}
function bytes(n: any): string {
  const v = Number(n || 0);
  if (v >= 1e9) return `${(v / 1e9).toFixed(2)} GB`;
  if (v >= 1e6) return `${(v / 1e6).toFixed(2)} MB`;
  if (v >= 1e3) return `${(v / 1e3).toFixed(1)} KB`;
  return `${v} B`;
}

export default function ResultsTab({ store }: { store: Store }) {
  const id = store.activeRunId;
  const [res, setRes] = useState<any>(null);
  const [waiting, setWaiting] = useState(false);

  useEffect(() => {
    if (!id) return;
    let stop = false;
    const poll = async () => {
      try {
        const r = await api.runResults(id);
        if (stop) return;
        setRes(r);
        if (!r.available) {
          setWaiting(true);
          setTimeout(poll, 2500);
        } else {
          setWaiting(false);
        }
      } catch {
        if (!stop) setTimeout(poll, 2500);
      }
    };
    poll();
    return () => {
      stop = true;
    };
  }, [id]);

  const validateId = store.activeValidateRunId;

  if (!id && !validateId) {
    return (
      <div className="empty-state">
        No active run. Configure hardware and click <b>Run</b>, then return here for results.
      </div>
    );
  }
  if (!id && validateId) {
    // Validation-only result (standalone Validate action).
    return (
      <div className="results-wrap">
        <h2 style={{ marginTop: 0 }}>Results</h2>
        <ValidationPanel runId={validateId} />
      </div>
    );
  }
  if (!res || !res.available) {
    return (
      <div className="empty-state">
        {waiting ? "Simulation running… results will appear when scheduling completes." : "Loading results…"}
      </div>
    );
  }

  const ppa = res.ppa || {};
  const perf = res.performance || {};
  const sram = res.per_sram_traffic || {};
  const sched = res.schedule || {};

  return (
    <div className="results-wrap">
      <h2 style={{ marginTop: 0 }}>
        Results <span className="muted mono">{res.accelerator_name || ""}</span>
      </h2>

      <div className="cards">
        <Card label="FPS" value={fmt(perf.fps, 3)} />
        <Card label="Frame time" value={fmt(perf.frame_time_s, 4)} unit="s" />
        <Card label="Total area" value={fmt(ppa.total_area_um2)} unit="mm²" />
        <Card label="SRAM / Logic area" value={`${fmt(ppa.sram_area_um2)} / ${fmt(ppa.logic_area_um2)}`} unit="mm²" />
        <Card label="Total power" value={fmt(ppa.total_power_uw ? ppa.total_power_uw / 1000 : null)} unit="mW" />
        <Card label="Total cycles" value={perf.total_cycles?.toLocaleString?.() || "—"} />
        <Card label="Frequency" value={fmt(perf.target_frequency_mhz, 0)} unit="MHz" />
        <Card label="Tech node" value={perf.technology_node_nm || "—"} unit="nm" />
      </div>

      <div className="panel">
        <h2>Schedule (Gantt)</h2>
        <Gantt entries={sched.entries || []} totalCycles={sched.total_cycles || 0} />
      </div>

      <div className="panel">
        <h2>Memory Topology</h2>
        <div className="iframe-wrap">
          {res.has_topology ? (
            <iframe src={api.topologyUrl(id!)} title="topology" />
          ) : (
            <div className="muted" style={{ padding: 16 }}>No topology view generated for this run.</div>
          )}
        </div>
      </div>

      <div className="panel">
        <h2>Per-SRAM Data Flow</h2>
        <table className="data">
          <thead>
            <tr>
              <th>SRAM Block</th>
              <th>Size</th>
              <th>SRAM Read</th>
              <th>SRAM Write</th>
              <th>DRAM Traffic</th>
              <th>Bank Conflicts</th>
            </tr>
          </thead>
          <tbody>
            {Object.entries(sram).map(([name, v]: [string, any]) => (
              <tr key={name}>
                <td>{name}</td>
                <td>{bytes(v.size_bytes)}</td>
                <td>{bytes(v.total_read_bytes)}</td>
                <td>{bytes(v.total_write_bytes)}</td>
                <td>{bytes(v.dram_traffic_bytes)}</td>
                <td>{(v.bank_conflicts || 0).toLocaleString()}</td>
              </tr>
            ))}
            {Object.keys(sram).length === 0 && (
              <tr><td colSpan={6} className="muted">No per-SRAM traffic (run without --no-ppa and a v2 memory config).</td></tr>
            )}
          </tbody>
        </table>
      </div>

      <div className="panel">
        <h2>Full Report</h2>
        {res.has_report ? (
          <a className="link" href={api.reportUrl(id!)} target="_blank" rel="noreferrer">
            Open the generated analysis report &rarr;
          </a>
        ) : (
          <span className="muted">No report generated.</span>
        )}
      </div>

      {validateId && <ValidationPanel runId={validateId} />}
    </div>
  );
}
