import { ModuleLibrary } from "../api";
import { FieldInput } from "../components/Field";
import { RFNode } from "./convert";
import { KIND_META } from "./HwNode";

interface Props {
  lib: ModuleLibrary;
  node: RFNode | null;
  onChangeName: (name: string) => void;
  onChangeField: (key: string, value: any) => void;
  onDelete: () => void;
}

export default function Inspector({ lib, node, onChangeName, onChangeField, onDelete }: Props) {
  if (!node) {
    return (
      <div className="inspector-empty">
        Select a node to edit its parameters, or drag a block from the palette onto the
        canvas.
      </div>
    );
  }
  const kind = node.data.kind;
  const spec = lib.node_types[kind];
  const meta = KIND_META[kind];
  // Group fields by their "group" attribute.
  const groups: Record<string, typeof spec.fields> = {};
  for (const f of spec.fields) {
    const g = (f as any).group || "General";
    (groups[g] = groups[g] || []).push(f);
  }

  return (
    <div>
      <div className="section">
        <div className="row-flex" style={{ justifyContent: "space-between" }}>
          <h3 style={{ margin: 0 }}>{meta?.label || kind} Node</h3>
          <button className="btn ghost" onClick={onDelete} title="Delete node">
            Delete
          </button>
        </div>
        <div className="field" style={{ marginTop: 10 }}>
          <label>Name / ID</label>
          <input value={node.data.name} onChange={(e) => onChangeName(e.target.value)} />
        </div>
      </div>

      <div className="section">
        {Object.entries(groups).map(([g, fields]) => (
          <div key={g}>
            <div className="group-title">{g}</div>
            {fields.map((f) => (
              <FieldInput
                key={f.key}
                spec={f}
                value={node.data.fields[f.key]}
                onChange={(v) => onChangeField(f.key, v)}
              />
            ))}
          </div>
        ))}
      </div>
    </div>
  );
}
