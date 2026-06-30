import { FieldSpec } from "../api";

export function FieldInput({
  spec,
  value,
  onChange,
}: {
  spec: FieldSpec;
  value: any;
  onChange: (v: any) => void;
}) {
  const v = value ?? spec.default;
  if (spec.type === "select") {
    return (
      <div className="field">
        <label title={spec.help}>{spec.label}</label>
        <select value={String(v)} onChange={(e) => onChange(coerce(spec, e.target.value))}>
          {(spec.options || []).map((o) => (
            <option key={String(o)} value={String(o)}>
              {String(o)}
            </option>
          ))}
        </select>
      </div>
    );
  }
  if (spec.type === "bool") {
    return (
      <div className="field row">
        <label title={spec.help}>{spec.label}</label>
        <input
          type="checkbox"
          checked={!!v}
          onChange={(e) => onChange(e.target.checked)}
        />
      </div>
    );
  }
  return (
    <div className="field">
      <label title={spec.help}>{spec.label}</label>
      <input
        type={spec.type === "number" ? "number" : "text"}
        value={v ?? ""}
        min={spec.min}
        max={spec.max}
        step={spec.step}
        onChange={(e) => onChange(coerce(spec, e.target.value))}
      />
    </div>
  );
}

function coerce(spec: FieldSpec, raw: string): any {
  if (spec.type === "number") {
    if (raw === "") return "";
    const n = Number(raw);
    return Number.isNaN(n) ? raw : n;
  }
  // For selects whose options are numbers (e.g. memory_model_version).
  if (spec.type === "select" && spec.options && typeof spec.options[0] === "number") {
    const n = Number(raw);
    return Number.isNaN(n) ? raw : n;
  }
  return raw;
}
