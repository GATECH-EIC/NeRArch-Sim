import { Edge, Node } from "reactflow";
import { GraphPayload, GraphEdge } from "../api";

export type RFNode = Node<{ kind: string; name: string; fields: Record<string, any> }>;
export type RFEdge = Edge<{ kind: string }>;

const EDGE_COLORS: Record<string, string> = {
  read: "#41d195",
  write: "#f5b454",
  backing: "#5a6678",
  dataflow: "#5b9dff",
};

export function styleEdge(e: RFEdge): RFEdge {
  const kind = e.data?.kind || "dataflow";
  return {
    ...e,
    label: kind,
    animated: kind === "read" || kind === "write",
    style: { stroke: EDGE_COLORS[kind] || "#888", strokeWidth: 2 },
    labelStyle: { fill: EDGE_COLORS[kind], fontSize: 10, fontWeight: 600 },
    labelBgStyle: { fill: "#0e1116" },
  };
}

// Infer the binding semantics from the two endpoints' kinds.
export function inferEdgeKind(srcKind: string, dstKind: string): string {
  if (srcKind === "compute" && (dstKind === "sram" || dstKind === "io")) return "write";
  if ((srcKind === "sram" || srcKind === "io") && dstKind === "compute") return "read";
  if ((srcKind === "sram" || srcKind === "io") && dstKind === "dram") return "backing";
  return "dataflow";
}

export function toGraphPayload(
  nodes: RFNode[],
  edges: RFEdge[],
  system: Record<string, any>
): GraphPayload {
  return {
    system,
    nodes: nodes.map((n) => ({
      id: n.id,
      kind: n.data.kind as any,
      name: n.data.name,
      data: n.data.fields,
      position: n.position,
    })),
    edges: edges.map<GraphEdge>((e) => ({
      id: e.id,
      source: e.source,
      target: e.target,
      kind: (e.data?.kind || "dataflow") as any,
    })),
  };
}

export function fromGraphPayload(graph: GraphPayload): { nodes: RFNode[]; edges: RFEdge[] } {
  const nodes: RFNode[] = graph.nodes.map((n) => ({
    id: n.id,
    type: "hw",
    position: n.position || { x: 0, y: 0 },
    data: { kind: n.kind, name: n.name, fields: { ...n.data } },
  }));
  const edges: RFEdge[] = graph.edges.map((e) =>
    styleEdge({
      id: e.id,
      source: e.source,
      target: e.target,
      data: { kind: e.kind },
    })
  );
  return { nodes, edges };
}

export function defaultFields(
  kind: string,
  lib: { node_types: Record<string, { fields: { key: string; default: any }[] }> }
): Record<string, any> {
  const out: Record<string, any> = {};
  const spec = lib.node_types[kind];
  if (spec) for (const f of spec.fields) out[f.key] = f.default;
  return out;
}
