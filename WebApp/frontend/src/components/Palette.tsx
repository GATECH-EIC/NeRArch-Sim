import { KIND_META } from "../hardware/HwNode";

const ITEMS = [
  { kind: "compute", desc: "Compute module" },
  { kind: "sram", desc: "On-chip SRAM" },
  { kind: "io", desc: "I/O FIFO" },
  { kind: "dram", desc: "DRAM / hierarchy" },
];

export default function Palette({ onAdd }: { onAdd: (kind: string) => void }) {
  return (
    <div className="section">
      <h3>Palette &mdash; click or drag onto canvas</h3>
      {ITEMS.map((it) => (
        <div
          key={it.kind}
          className="palette-item"
          title="Click to add, or drag onto the canvas"
          draggable
          onClick={() => onAdd(it.kind)}
          onDragStart={(e) => {
            e.dataTransfer.setData("application/nerarch-kind", it.kind);
            e.dataTransfer.effectAllowed = "move";
          }}
        >
          <span className="swatch" style={{ background: KIND_META[it.kind].color }} />
          <div style={{ flex: 1 }}>
            <div style={{ fontWeight: 600 }}>{KIND_META[it.kind].label}</div>
            <div className="muted" style={{ fontSize: 11 }}>{it.desc}</div>
          </div>
          <span className="muted" style={{ fontSize: 16, lineHeight: 1 }}>+</span>
        </div>
      ))}
      <div className="muted" style={{ fontSize: 11, marginTop: 6 }}>
        Connect compute &rarr; SRAM = write, SRAM &rarr; compute = read, SRAM &rarr; DRAM =
        backing.
      </div>
    </div>
  );
}
