import { useCallback, useEffect, useMemo, useState } from "react";
import {
  useNodesState,
  useEdgesState,
  addEdge,
  Connection,
} from "reactflow";
import { Store } from "../App";
import { api, GraphPayload, Validation } from "../api";
import HardwareCanvas from "../hardware/HardwareCanvas";
import Inspector from "../hardware/Inspector";
import Palette from "../components/Palette";
import WorkloadPanel from "../components/WorkloadPanel";
import RunPanel from "../components/RunPanel";
import {
  RFNode,
  RFEdge,
  defaultFields,
  fromGraphPayload,
  inferEdgeKind,
  styleEdge,
  toGraphPayload,
} from "../hardware/convert";
import { FieldInput } from "../components/Field";

let idSeq = 1;
const nextId = (kind: string) => `${kind}_${idSeq++}`;

export default function ConfigureTab({ store }: { store: Store }) {
  const lib = store.lib;
  const [nodes, setNodes, onNodesChange] = useNodesState([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState([]);
  const [system, setSystem] = useState<Record<string, any>>(store.graph.system);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [configs, setConfigs] = useState<{ stem: string; file: string }[]>([]);
  const [validation, setValidation] = useState<Validation | null>(null);

  useEffect(() => {
    api.listConfigs().then((r) => setConfigs(r.configs));
  }, []);

  // Keep the shared store's graph in sync so other tabs/panels can read it.
  useEffect(() => {
    store.setGraph(toGraphPayload(nodes as RFNode[], edges as RFEdge[], system));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [nodes, edges, system]);

  const currentGraph = useCallback(
    (): GraphPayload => toGraphPayload(nodes as RFNode[], edges as RFEdge[], system),
    [nodes, edges, system]
  );

  const onConnectNode = useCallback(
    (params: Connection, srcKind: string, dstKind: string) => {
      const kind = inferEdgeKind(srcKind, dstKind);
      setEdges((eds) =>
        addEdge(
          styleEdge({
            id: `e_${idSeq++}`,
            source: params.source!,
            target: params.target!,
            data: { kind },
          }),
          eds
        ) as RFEdge[]
      );
    },
    [setEdges]
  );

  const makeNode = useCallback(
    (kind: string, pos: { x: number; y: number }): RFNode | null => {
      if (!lib) return null;
      const id = nextId(kind);
      const fields = defaultFields(kind, lib);
      const name =
        kind === "compute" ? `module_${idSeq}` : kind === "dram" ? "DRAM" : `${kind}_${idSeq}`;
      if (kind === "sram" || kind === "io") fields["id"] = name;
      return { id, type: "hw", position: pos, data: { kind, name, fields } };
    },
    [lib]
  );

  const onDropNode = useCallback(
    (kind: string, pos: { x: number; y: number }) => {
      const node = makeNode(kind, pos);
      if (node) setNodes((nds) => nds.concat(node as any));
    },
    [makeNode, setNodes]
  );

  // Click-to-add fallback (in addition to drag-and-drop): stagger placement so
  // new nodes don't stack on top of each other.
  const onAddNode = useCallback(
    (kind: string) => {
      const node = makeNode(kind, { x: 0, y: 0 });
      if (!node) return;
      setNodes((nds) => {
        const offset = nds.length * 36;
        node.position = { x: 120 + (offset % 240), y: 60 + offset };
        const created = nds.concat(node as any);
        return created;
      });
      setSelectedId(node.id);
    },
    [makeNode, setNodes]
  );

  const selectedNode = useMemo(
    () => (nodes as RFNode[]).find((n) => n.id === selectedId) || null,
    [nodes, selectedId]
  );

  const updateField = (key: string, value: any) => {
    setNodes((nds) =>
      nds.map((n) =>
        n.id === selectedId
          ? { ...n, data: { ...n.data, fields: { ...(n.data as any).fields, [key]: value } } }
          : n
      )
    );
  };
  const updateName = (name: string) => {
    setNodes((nds) =>
      nds.map((n) => (n.id === selectedId ? { ...n, data: { ...n.data, name } } : n))
    );
  };
  const deleteSelected = () => {
    setNodes((nds) => nds.filter((n) => n.id !== selectedId));
    setEdges((eds) => eds.filter((e) => e.source !== selectedId && e.target !== selectedId));
    setSelectedId(null);
  };

  const loadConfig = async (stem: string) => {
    if (!stem) return;
    const { graph } = await api.loadConfig(stem);
    const { nodes: n, edges: e } = fromGraphPayload(graph);
    setNodes(n as any);
    setEdges(e as any);
    setSystem(graph.system);
    setSelectedId(null);
    setValidation(null);
  };

  const newCanvas = () => {
    setNodes([]);
    setEdges([]);
    setSelectedId(null);
    setValidation(null);
  };

  const validate = async () => {
    const v = await api.validateConfig(currentGraph());
    setValidation(v);
  };

  const saveCanvas = async (name: string) => {
    const res = await api.saveConfig(name, currentGraph());
    setValidation(res.validation);
    const list = await api.listConfigs();
    setConfigs(list.configs);
    return { file: res.file, path: res.path };
  };

  if (!lib) return <div className="empty-state">Loading module library…</div>;

  return (
    <div className="configure-grid">
      {/* Left column */}
      <div className="col col-left">
        <div className="section">
          <h3>Hardware Config</h3>
          <div className="field">
            <label>Load existing</label>
            <select defaultValue="" onChange={(e) => loadConfig(e.target.value)}>
              <option value="">— choose —</option>
              {configs.map((c) => (
                <option key={c.stem} value={c.stem}>{c.file}</option>
              ))}
            </select>
          </div>
          <div className="btn-row">
            <button className="btn ghost" onClick={newCanvas}>New</button>
            <button className="btn" onClick={validate}>Validate</button>
          </div>
          {validation && (
            <div style={{ marginTop: 10 }}>
              <div className={`banner ${validation.ok ? "ok" : "err"}`}>
                {validation.ok ? "Config is valid." : "Config has errors."}
              </div>
              {validation.errors.map((er, i) => (
                <div key={i} className="banner err">{er}</div>
              ))}
              {validation.warnings.map((w, i) => (
                <div key={i} className="banner warn">{w}</div>
              ))}
            </div>
          )}
        </div>

        <Palette onAdd={onAddNode} />
        <WorkloadPanel
          workload={store.workload}
          setWorkload={store.setWorkload}
          dataflow={store.dataflow}
          setDataflow={store.setDataflow}
        />
        <RunPanel store={store} onSaveCanvas={saveCanvas} />
      </div>

      {/* Canvas */}
      <div className="canvas-col">
        <HardwareCanvas
          nodes={nodes as RFNode[]}
          edges={edges as RFEdge[]}
          onNodesChange={onNodesChange}
          onEdgesChange={onEdgesChange}
          setEdges={setEdges as any}
          onConnectNode={onConnectNode}
          onSelect={setSelectedId}
          onDropNode={onDropNode}
        />
      </div>

      {/* Right column: inspector + system */}
      <div className="col col-right">
        <Inspector
          lib={lib}
          node={selectedNode}
          onChangeName={updateName}
          onChangeField={updateField}
          onDelete={deleteSelected}
        />
        <div className="section">
          <h3>System Settings</h3>
          {lib.system_fields.map((f) => (
            <FieldInput
              key={f.key}
              spec={f}
              value={system[f.key]}
              onChange={(v) => setSystem({ ...system, [f.key]: v })}
            />
          ))}
        </div>
      </div>
    </div>
  );
}
