import { useEffect, useState } from "react";
import { api, ValidationResult } from "../api";

function verdictClass(v: string): string {
  if (v.startsWith("PASS")) return "ok";
  return "err";
}

export default function ValidationPanel({ runId }: { runId: string }) {
  const [v, setV] = useState<ValidationResult | null>(null);

  useEffect(() => {
    let stop = false;
    const poll = async () => {
      try {
        const r = await api.runValidation(runId);
        if (stop) return;
        setV(r);
        if (!r.ready && r.status === "running") {
          setTimeout(poll, 2500);
        }
      } catch {
        if (!stop) setTimeout(poll, 3000);
      }
    };
    poll();
    return () => {
      stop = true;
    };
  }, [runId]);

  if (!v) {
    return (
      <div className="panel">
        <h2>Operator-Graph Validation</h2>
        <div className="muted" style={{ padding: 8 }}>Loading…</div>
      </div>
    );
  }
  if (!v.ready) {
    return (
      <div className="panel">
        <h2>Operator-Graph Validation</h2>
        <div className="muted" style={{ padding: 8 }}>
          {v.status === "error" ? "Validation failed before producing a report." : "Validation running…"}
        </div>
      </div>
    );
  }

  const rep = v.report!;
  const fn = rep.functional;
  const st = rep.structural;
  const images = v.images || {};

  return (
    <div className="panel">
      <h2>Operator-Graph Validation</h2>
      <div style={{ display: "flex", alignItems: "center", gap: 12, marginBottom: 12 }}>
        <span className={`pill ${verdictClass(rep.verdict)}`} style={{ fontWeight: 600 }}>
          {rep.verdict}
        </span>
        <span className="muted" style={{ fontSize: 12 }}>
          PSNR ≥ {rep.thresholds.psnr_threshold_db} dB · ablation ≥ {rep.thresholds.ablation_margin_db} dB
        </span>
      </div>
      {rep.verdict_reasons?.length > 0 && (
        <ul className="muted" style={{ fontSize: 12, marginTop: 0 }}>
          {rep.verdict_reasons.map((r, i) => <li key={i}>{r}</li>)}
        </ul>
      )}

      <h3 style={{ marginBottom: 4 }}>Structural</h3>
      {st ? (
        <table className="data">
          <tbody>
            {(st.checks || []).map((c) => (
              <tr key={c.name}>
                <td style={{ width: 28 }}>{c.pass ? "✓" : "✗"}</td>
                <td>{c.name}</td>
                <td className="muted">{c.detail}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <div className="muted">No structural result.</div>
      )}

      <h3 style={{ marginBottom: 4 }}>Functional Replay</h3>
      {fn && fn.supported ? (
        <>
          <div className="cards" style={{ marginBottom: 8 }}>
            <div className="card">
              <div className="label">Replay vs render (fidelity)</div>
              <div className="value">{fn.psnr_replay_vs_render ?? fn.psnr_force_recompute}<span className="unit"> dB</span></div>
            </div>
            <div className="card">
              <div className="label">Replay vs ground truth</div>
              <div className="value">{fn.psnr_replay_vs_gt ?? "—"}<span className="unit"> dB</span></div>
            </div>
            <div className="card">
              <div className="label">nerfstudio vs ground truth</div>
              <div className="value">{fn.psnr_nerfstudio_vs_gt ?? "—"}<span className="unit"> dB</span></div>
            </div>
            <div className="card">
              <div className="label">Rays replayed</div>
              <div className="value">{fn.n_rays?.toLocaleString?.()}</div>
            </div>
          </div>

          {fn.gt_parity_checked && (
            <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 12 }}>
              <span className={`pill ${fn.gt_parity_pass ? "ok" : "err"}`}>
                GT parity {fn.gt_parity_pass ? "PASS" : "FAIL"}
              </span>
              <span className="muted" style={{ fontSize: 12 }}>
                |replay-vs-GT − nerfstudio-vs-GT| = {fn.gt_parity_delta} dB
                {rep.thresholds.gt_parity_margin_db != null && ` (margin ${rep.thresholds.gt_parity_margin_db} dB)`}
              </span>
            </div>
          )}

          {(images.ground_truth || images.nerfstudio_render || images.replay) && (
            <div style={{ display: "flex", gap: 16, flexWrap: "wrap", marginBottom: 12 }}>
              {images.ground_truth && (
                <figure style={{ margin: 0 }}>
                  <img src={images.ground_truth} alt="ground truth" style={{ maxWidth: 240, borderRadius: 6 }} />
                  <figcaption className="muted" style={{ fontSize: 12 }}>ground truth</figcaption>
                </figure>
              )}
              {images.nerfstudio_render && (
                <figure style={{ margin: 0 }}>
                  <img src={images.nerfstudio_render} alt="nerfstudio render" style={{ maxWidth: 240, borderRadius: 6 }} />
                  <figcaption className="muted" style={{ fontSize: 12 }}>nerfstudio render</figcaption>
                </figure>
              )}
              {images.replay && (
                <figure style={{ margin: 0 }}>
                  <img src={images.replay} alt="replay" style={{ maxWidth: 240, borderRadius: 6 }} />
                  <figcaption className="muted" style={{ fontSize: 12 }}>operator-graph replay</figcaption>
                </figure>
              )}
            </div>
          )}

          <h4 style={{ marginBottom: 4 }}>Stage Ablations</h4>
          <table className="data">
            <thead>
              <tr><th>Stage</th><th>PSNR (dB)</th><th>Drop (dB)</th><th>Result</th></tr>
            </thead>
            <tbody>
              {(fn.ablations || []).map((a) => (
                <tr key={a.stage}>
                  <td>{a.stage}</td>
                  <td>{a.psnr}</td>
                  <td>{a.psnr_drop}</td>
                  <td className={a.pass ? "ok" : "err"}>{a.pass ? "PASS" : "FAIL"}</td>
                </tr>
              ))}
              {(!fn.ablations || fn.ablations.length === 0) && (
                <tr><td colSpan={4} className="muted">Ablation disabled.</td></tr>
              )}
            </tbody>
          </table>
        </>
      ) : (
        <div className="muted" style={{ padding: 8 }}>
          {fn?.error || "Functional replay unsupported for this trace (no NeRF volumetric capture). Structural-only."}
        </div>
      )}
    </div>
  );
}
