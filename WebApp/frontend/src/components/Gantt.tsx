interface Entry {
  op_id?: string;
  hw_unit?: string;
  start_cycle?: number;
  duration?: number;
}

const PALETTE = [
  "#5b9dff", "#41d195", "#f5b454", "#ff8a4c", "#7c5cff",
  "#e06c9f", "#4cc9f0", "#9b8cff", "#f78c6b", "#52c41a",
];

function colorFor(key: string): string {
  let h = 0;
  for (let i = 0; i < key.length; i++) h = (h * 31 + key.charCodeAt(i)) >>> 0;
  return PALETTE[h % PALETTE.length];
}

export default function Gantt({
  entries,
  totalCycles,
}: {
  entries: Entry[];
  totalCycles: number;
}) {
  if (!entries.length || totalCycles <= 0) {
    return <div className="muted">No schedule entries to display.</div>;
  }
  // Group by hw_unit.
  const rows: Record<string, Entry[]> = {};
  for (const e of entries) {
    const hw = e.hw_unit || "unknown";
    (rows[hw] = rows[hw] || []).push(e);
  }
  const units = Object.keys(rows).sort();

  return (
    <div className="gantt">
      {units.map((u) => (
        <div className="gantt-row" key={u}>
          <div className="gantt-label" title={u}>{u}</div>
          <div className="gantt-track">
            {rows[u].map((e, i) => {
              const start = e.start_cycle || 0;
              const dur = Math.max(e.duration || 0, 0);
              const left = (start / totalCycles) * 100;
              const width = Math.max((dur / totalCycles) * 100, 0.15);
              return (
                <div
                  key={i}
                  className="gantt-bar"
                  title={`${e.op_id || ""}  start=${start} dur=${dur}`}
                  style={{
                    left: `${left}%`,
                    width: `${width}%`,
                    background: colorFor(u),
                  }}
                />
              );
            })}
          </div>
        </div>
      ))}
      <div className="muted" style={{ fontSize: 11, marginTop: 6 }}>
        {entries.length.toLocaleString()} operations across {units.length} hardware units &middot;{" "}
        {totalCycles.toLocaleString()} cycles total
      </div>
    </div>
  );
}
