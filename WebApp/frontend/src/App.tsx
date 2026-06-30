import { useEffect, useState } from "react";
import { api, GraphPayload, ModuleLibrary, RunInfo } from "./api";
import ConfigureTab from "./tabs/ConfigureTab";
import ResultsTab from "./tabs/ResultsTab";
import RunsTab from "./tabs/RunsTab";

export type Workload = { pipeline: string; dataset: string; B: number; N: number };
export type Dataflow = { alpha: number; beta: number; optimizationConfig: string };

export interface Store {
  lib: ModuleLibrary | null;
  graph: GraphPayload;
  setGraph: (g: GraphPayload) => void;
  workload: Workload;
  setWorkload: (w: Workload) => void;
  dataflow: Dataflow;
  setDataflow: (d: Dataflow) => void;
  activeRunId: string | null;
  setActiveRunId: (id: string | null) => void;
  activeValidateRunId: string | null;
  setActiveValidateRunId: (id: string | null) => void;
  goTab: (t: TabKey) => void;
}

type TabKey = "configure" | "results" | "runs";

const emptyGraph: GraphPayload = {
  system: {
    accelerator_name: "MY_ACCEL",
    accelerator_type: "Neural Rendering Accelerator",
    target_frequency_mhz: 1000,
    technology_node_nm: 28,
    supply_voltage_v: 1.0,
    memory_model_version: 2,
  },
  nodes: [],
  edges: [],
};

export default function App() {
  const [tab, setTab] = useState<TabKey>("configure");
  const [lib, setLib] = useState<ModuleLibrary | null>(null);
  const [graph, setGraph] = useState<GraphPayload>(emptyGraph);
  const [workload, setWorkload] = useState<Workload>({
    pipeline: "icarus",
    dataset: "lego",
    B: 4096,
    N: 64,
  });
  const [dataflow, setDataflow] = useState<Dataflow>({
    alpha: 0.6,
    beta: 0.4,
    optimizationConfig: "",
  });
  const [activeRunId, setActiveRunId] = useState<string | null>(null);
  const [activeValidateRunId, setActiveValidateRunId] = useState<string | null>(null);

  useEffect(() => {
    api.moduleLibrary().then(setLib).catch((e) => console.error(e));
  }, []);

  const store: Store = {
    lib,
    graph,
    setGraph,
    workload,
    setWorkload,
    dataflow,
    setDataflow,
    activeRunId,
    setActiveRunId,
    activeValidateRunId,
    setActiveValidateRunId,
    goTab: setTab,
  };

  return (
    <div className="app">
      <div className="topbar">
        <div className="brand">
          <div className="logo" />
          <div>
            NeRArch-Sim <span className="sub">Studio</span>
          </div>
        </div>
        <div className="tabs">
          <button
            className={`tab ${tab === "configure" ? "active" : ""}`}
            onClick={() => setTab("configure")}
          >
            Configure
          </button>
          <button
            className={`tab ${tab === "results" ? "active" : ""}`}
            onClick={() => setTab("results")}
          >
            Results
          </button>
          <button
            className={`tab ${tab === "runs" ? "active" : ""}`}
            onClick={() => setTab("runs")}
          >
            Runs
          </button>
        </div>
        <div className="spacer" />
        <div className="pill">before / after simulation &mdash; no command line required</div>
      </div>

      <div className="content">
        {tab === "configure" && <ConfigureTab store={store} />}
        {tab === "results" && <ResultsTab store={store} />}
        {tab === "runs" && <RunsTab store={store} />}
      </div>
    </div>
  );
}
