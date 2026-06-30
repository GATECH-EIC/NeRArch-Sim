import { Handle, Position, NodeProps } from "reactflow";

export const KIND_META: Record<
  string,
  { color: string; label: string }
> = {
  compute: { color: "#5b9dff", label: "Compute" },
  sram: { color: "#7c5cff", label: "SRAM" },
  dram: { color: "#e06c9f", label: "DRAM" },
  io: { color: "#f5b454", label: "I/O FIFO" },
};

const TYPE_COLOR: Record<string, string> = {
  SAMPLING: "#f5b454",
  ENCODING: "#ff8a4c",
  FIELD_COMPUTATION: "#5b9dff",
  MLP: "#5b9dff",
  BLENDING: "#41d195",
  VOLUME_RENDERING: "#41d195",
  SORTING: "#9b8cff",
  MEMORY_INTERFACE: "#e06c9f",
};

export default function HwNode({ data, selected }: NodeProps) {
  const kind: string = data.kind;
  const fields: Record<string, any> = data.fields || {};
  const meta = KIND_META[kind] || { color: "#888", label: kind };
  let headColor = meta.color;
  if (kind === "compute" && fields["module_type"]) {
    headColor = TYPE_COLOR[fields["module_type"]] || meta.color;
  }

  const rows: [string, any][] = [];
  if (kind === "compute") {
    rows.push(["type", fields["module_type"]]);
    rows.push(["count", fields["count"]]);
    if (fields["resources.area_um2"])
      rows.push(["area", fmtArea(fields["resources.area_um2"])]);
  } else if (kind === "sram" || kind === "io") {
    rows.push(["size", `${fields["size_kb"] ?? "?"} KB`]);
    rows.push(["banks", fields["banks"]]);
    rows.push(["ports", `${fields["read_ports"] ?? "?"}R/${fields["write_ports"] ?? "?"}W`]);
  } else if (kind === "dram") {
    rows.push(["type", fields["type"]]);
    rows.push(["BW", `${fields["bandwidth_gbps"] ?? "?"} GB/s`]);
  }

  return (
    <div className={`node-card ${selected ? "selected" : ""}`}>
      <Handle type="target" position={Position.Left} className="handle-write" />
      <div className="node-head" style={{ background: headColor }}>
        {data.name} <span className="node-tag">{meta.label}</span>
      </div>
      <div className="node-body">
        {rows.map(([k, v]) => (
          <div className="kv" key={k}>
            <span>{k}</span>
            <span>{String(v ?? "-")}</span>
          </div>
        ))}
      </div>
      <Handle type="source" position={Position.Right} className="handle-read" />
    </div>
  );
}

function fmtArea(um2: number): string {
  const v = Number(um2);
  if (v >= 1e6) return `${(v / 1e6).toFixed(2)} mm2`;
  if (v >= 1e3) return `${(v / 1e3).toFixed(0)}k um2`;
  return `${v} um2`;
}
