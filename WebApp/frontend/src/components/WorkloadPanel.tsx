import { useEffect, useState } from "react";
import { api } from "../api";
import { Workload, Dataflow } from "../App";

export default function WorkloadPanel({
  workload,
  setWorkload,
  dataflow,
  setDataflow,
}: {
  workload: Workload;
  setWorkload: (w: Workload) => void;
  dataflow: Dataflow;
  setDataflow: (d: Dataflow) => void;
}) {
  const [pipelines, setPipelines] = useState<string[]>([]);
  const [datasets, setDatasets] = useState<string[]>([]);
  const [optConfigs, setOptConfigs] = useState<{ file: string; path: string; name: string }[]>([]);

  useEffect(() => {
    api.pipelines().then((r) => setPipelines(r.pipelines.map((p) => p.name)));
    api.datasets().then((r) => setDatasets(r.datasets.map((d) => d.name)));
    api.optimizationConfigs().then((r) => setOptConfigs(r.configs));
  }, []);

  return (
    <>
      <div className="section">
        <h3>Workload</h3>
        <div className="field">
          <label>Pipeline</label>
          <select
            value={workload.pipeline}
            onChange={(e) => setWorkload({ ...workload, pipeline: e.target.value })}
          >
            {pipelines.map((p) => (
              <option key={p} value={p}>{p}</option>
            ))}
          </select>
        </div>
        <div className="field">
          <label>Dataset / scene</label>
          <select
            value={workload.dataset}
            onChange={(e) => setWorkload({ ...workload, dataset: e.target.value })}
          >
            {datasets.length === 0 && <option value="">(none found)</option>}
            {datasets.map((d) => (
              <option key={d} value={d}>{d}</option>
            ))}
          </select>
        </div>
        <div className="field row">
          <div style={{ flex: 1 }}>
            <label>Rays (B)</label>
            <input
              type="number"
              value={workload.B}
              onChange={(e) => setWorkload({ ...workload, B: Number(e.target.value) })}
            />
          </div>
          <div style={{ flex: 1 }}>
            <label>Samples (N)</label>
            <input
              type="number"
              value={workload.N}
              onChange={(e) => setWorkload({ ...workload, N: Number(e.target.value) })}
            />
          </div>
        </div>
      </div>

      <div className="section">
        <h3>Dataflow / Scheduler</h3>
        <div className="field">
          <label title="DAGS successor-count weight">DAGS alpha: {dataflow.alpha.toFixed(2)}</label>
          <input
            type="range" min={0} max={1} step={0.05} value={dataflow.alpha}
            onChange={(e) => setDataflow({ ...dataflow, alpha: Number(e.target.value) })}
          />
        </div>
        <div className="field">
          <label title="DAGS critical-resource weight">DAGS beta: {dataflow.beta.toFixed(2)}</label>
          <input
            type="range" min={0} max={1} step={0.05} value={dataflow.beta}
            onChange={(e) => setDataflow({ ...dataflow, beta: Number(e.target.value) })}
          />
        </div>
        <div className="field">
          <label>Optimization config</label>
          <select
            value={dataflow.optimizationConfig}
            onChange={(e) => setDataflow({ ...dataflow, optimizationConfig: e.target.value })}
          >
            <option value="">(none / disabled)</option>
            {optConfigs.map((c) => (
              <option key={c.path} value={c.path}>{c.name}</option>
            ))}
          </select>
        </div>
      </div>
    </>
  );
}
