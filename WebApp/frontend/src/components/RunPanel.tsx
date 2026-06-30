import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { Store } from "../App";

export default function RunPanel({
  store,
  onSaveCanvas,
}: {
  store: Store;
  onSaveCanvas: (name: string) => Promise<{ file: string; path: string } | null>;
}) {
  const [configs, setConfigs] = useState<{ file: string; stem: string; path: string }[]>([]);
  const [traces, setTraces] = useState<{ path: string; rel: string; size_bytes: number }[]>([]);
  const [hwPath, setHwPath] = useState("");
  const [tracePath, setTracePath] = useState("");
  const [reportFormat, setReportFormat] = useState("html");
  const [noPpa, setNoPpa] = useState(false);
  const [basicParser, setBasicParser] = useState(false);
  const [validateAfter, setValidateAfter] = useState(false);
  const [psnrThreshold, setPsnrThreshold] = useState(35);
  const [ablationMargin, setAblationMargin] = useState(10);
  const [saveName, setSaveName] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const refresh = () => {
    api.listConfigs().then((r) => {
      setConfigs(r.configs);
      if (!hwPath && r.configs.length) setHwPath(r.configs[0].path);
    });
    api.traces().then((r) => {
      setTraces(r.traces);
      if (!tracePath && r.traces.length) setTracePath(r.traces[0].path);
    });
  };
  useEffect(refresh, []);

  const doSave = async () => {
    const name = saveName.trim() || store.graph.system.accelerator_name || "my_accel";
    setBusy(true);
    setMsg(null);
    try {
      const res = await onSaveCanvas(name);
      if (res) {
        setMsg(`Saved ${res.file}`);
        const list = await api.listConfigs();
        setConfigs(list.configs);
        setHwPath(res.path);
      }
    } catch (e: any) {
      setMsg(`Save failed: ${e.message}`);
    } finally {
      setBusy(false);
    }
  };

  const doUpload = async (f: File) => {
    setBusy(true);
    try {
      const res = await api.uploadTrace(f);
      const list = await api.traces();
      setTraces(list.traces);
      setTracePath(res.path);
    } finally {
      setBusy(false);
    }
  };

  const doRun = async () => {
    if (!hwPath || !tracePath) {
      setMsg("Select a hardware config and a trace.");
      return;
    }
    setBusy(true);
    setMsg(null);
    try {
      const run = await api.startRun({
        trace: tracePath,
        hardware_config: hwPath,
        optimization_config: store.dataflow.optimizationConfig || null,
        report_format: reportFormat,
        no_ppa: noPpa,
        basic_parser: basicParser,
        alpha: store.dataflow.alpha,
        beta: store.dataflow.beta,
      });
      store.setActiveRunId(run.id);
      if (validateAfter) {
        const v = await api.startValidate({
          trace: tracePath,
          psnr_threshold: psnrThreshold,
          ablation_margin: ablationMargin,
        });
        store.setActiveValidateRunId(v.id);
      }
      store.goTab("runs");
    } catch (e: any) {
      setMsg(`Run failed: ${e.message}`);
    } finally {
      setBusy(false);
    }
  };

  const doValidate = async () => {
    if (!tracePath) {
      setMsg("Select a trace to validate.");
      return;
    }
    setBusy(true);
    setMsg(null);
    try {
      const v = await api.startValidate({
        trace: tracePath,
        psnr_threshold: psnrThreshold,
        ablation_margin: ablationMargin,
      });
      store.setActiveValidateRunId(v.id);
      store.setActiveRunId(v.id);
      store.goTab("runs");
    } catch (e: any) {
      setMsg(`Validate failed: ${e.message}`);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="section">
      <h3>Run Simulation</h3>

      <div className="field">
        <label>Hardware config</label>
        <select value={hwPath} onChange={(e) => setHwPath(e.target.value)}>
          {configs.map((c) => (
            <option key={c.path} value={c.path}>{c.file}</option>
          ))}
        </select>
      </div>

      <div className="field row">
        <input
          placeholder="save canvas as..."
          value={saveName}
          onChange={(e) => setSaveName(e.target.value)}
        />
        <button className="btn" disabled={busy} onClick={doSave}>Save</button>
      </div>

      <div className="field">
        <label>Execution DAG trace (.pkl)</label>
        <select value={tracePath} onChange={(e) => setTracePath(e.target.value)}>
          {traces.map((t) => (
            <option key={t.path} value={t.path}>
              {t.rel} ({(t.size_bytes / 1e6).toFixed(1)} MB)
            </option>
          ))}
        </select>
      </div>
      <div className="btn-row">
        <button className="btn ghost" onClick={() => fileRef.current?.click()}>Upload trace</button>
        <input
          ref={fileRef}
          type="file"
          accept=".pkl"
          style={{ display: "none" }}
          onChange={(e) => e.target.files && doUpload(e.target.files[0])}
        />
      </div>

      <div className="group-title">Options</div>
      <div className="field">
        <label>Report format</label>
        <select value={reportFormat} onChange={(e) => setReportFormat(e.target.value)}>
          <option value="html">html</option>
          <option value="json">json</option>
          <option value="text">text</option>
        </select>
      </div>
      <div className="field row">
        <label>Skip PPA (faster)</label>
        <input type="checkbox" checked={noPpa} onChange={(e) => setNoPpa(e.target.checked)} />
      </div>
      <div className="field row">
        <label>Basic parser</label>
        <input type="checkbox" checked={basicParser} onChange={(e) => setBasicParser(e.target.checked)} />
      </div>

      <div className="group-title">Operator-graph validation</div>
      <div className="field row">
        <label>Validate operator graph after run</label>
        <input
          type="checkbox"
          checked={validateAfter}
          onChange={(e) => setValidateAfter(e.target.checked)}
        />
      </div>
      <div className="field row">
        <label>PSNR threshold (dB)</label>
        <input
          type="number"
          value={psnrThreshold}
          onChange={(e) => setPsnrThreshold(Number(e.target.value))}
        />
      </div>
      <div className="field row">
        <label>Ablation margin (dB)</label>
        <input
          type="number"
          value={ablationMargin}
          onChange={(e) => setAblationMargin(Number(e.target.value))}
        />
      </div>

      <div className="btn-row" style={{ marginTop: 8 }}>
        <button className="btn primary" disabled={busy} onClick={doRun}>
          Run &rarr;
        </button>
        <button className="btn ghost" disabled={busy} onClick={doValidate}>
          Validate graph
        </button>
      </div>
      {msg && <div className="muted" style={{ marginTop: 8, fontSize: 12 }}>{msg}</div>}
    </div>
  );
}
