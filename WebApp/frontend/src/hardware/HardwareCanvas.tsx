import { useCallback, useMemo, useRef } from "react";
import ReactFlow, {
  Background,
  Controls,
  MiniMap,
  ReactFlowProvider,
  addEdge,
  Connection,
  Node,
  Edge,
  useReactFlow,
  ReactFlowInstance,
} from "reactflow";
import HwNode from "./HwNode";
import { RFEdge, RFNode, inferEdgeKind, styleEdge } from "./convert";

interface Props {
  nodes: RFNode[];
  edges: RFEdge[];
  onNodesChange: any;
  onEdgesChange: any;
  setEdges: (updater: (e: RFEdge[]) => RFEdge[]) => void;
  onConnectNode: (params: Connection, srcKind: string, dstKind: string) => void;
  onSelect: (id: string | null) => void;
  onDropNode: (kind: string, pos: { x: number; y: number }) => void;
}

function CanvasInner(props: Props) {
  const { nodes, edges, onNodesChange, onEdgesChange, onConnectNode, onSelect, onDropNode } = props;
  const wrapper = useRef<HTMLDivElement>(null);
  const rf = useReactFlow();
  const nodeTypes = useMemo(() => ({ hw: HwNode }), []);

  const onConnect = useCallback(
    (params: Connection) => {
      const src = nodes.find((n) => n.id === params.source);
      const dst = nodes.find((n) => n.id === params.target);
      onConnectNode(params, src?.data.kind || "", dst?.data.kind || "");
    },
    [nodes, onConnectNode]
  );

  const onDragOver = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    e.dataTransfer.dropEffect = "move";
  }, []);

  const onDrop = useCallback(
    (e: React.DragEvent) => {
      e.preventDefault();
      const kind = e.dataTransfer.getData("application/nerarch-kind");
      if (!kind) return;
      const pos = rf.screenToFlowPosition({ x: e.clientX, y: e.clientY });
      onDropNode(kind, pos);
    },
    [rf, onDropNode]
  );

  return (
    <div ref={wrapper} style={{ width: "100%", height: "100%" }}>
      <ReactFlow
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        onNodesChange={onNodesChange}
        onEdgesChange={onEdgesChange}
        onConnect={onConnect}
        onDrop={onDrop}
        onDragOver={onDragOver}
        onSelectionChange={(sel) => onSelect(sel.nodes[0]?.id ?? null)}
        fitView
        proOptions={{ hideAttribution: true }}
        defaultEdgeOptions={{ type: "smoothstep" }}
      >
        <Background color="#283142" gap={18} />
        <Controls />
        <MiniMap
          pannable
          zoomable
          nodeColor={(n: Node) => {
            const k = (n.data as any)?.kind;
            return k === "sram" ? "#7c5cff" : k === "dram" ? "#e06c9f" : k === "io" ? "#f5b454" : "#5b9dff";
          }}
          style={{ background: "#11161e" }}
        />
      </ReactFlow>
    </div>
  );
}

export default function HardwareCanvas(props: Props) {
  return (
    <ReactFlowProvider>
      <CanvasInner {...props} />
    </ReactFlowProvider>
  );
}

export { addEdge };
export type { ReactFlowInstance };
