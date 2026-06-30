#!/usr/bin/env python3
"""
`nerarch_sim validate` - operator-graph validation.

Transforms a traced DAG into the operator graph and validates it via:
  * structural checks (DAG / taxonomy stages / renderer wiring),
  * functional forced-recompute replay vs the nerfstudio reference (PSNR), and
  * stage-ablation sensitivity.

Returns 0 on PASS, 1 on FAIL (use --strict to also fail on structural-only).
"""

from __future__ import annotations

import sys
from pathlib import Path


def _resolve_dag(target: str) -> Path:
    """Accept either a DAG .pkl or a directory containing execution_dag.pkl."""
    p = Path(target).resolve()
    if p.is_file():
        return p
    if p.is_dir():
        for name in ("execution_dag.pkl", "execution_dag_grouped.pkl"):
            cand = p / name
            if cand.exists():
                return cand
        pkls = sorted(p.glob("*.pkl"))
        if pkls:
            return pkls[0]
        # Analysis dirs sometimes nest the trace under traces/ or input/.
        for sub in ("traces", "input"):
            cands = sorted((p / sub).rglob("execution_dag.pkl"))
            if cands:
                return cands[0]
    raise FileNotFoundError(f"Could not locate a DAG (.pkl) at: {target}")


def run_validate_command(args, verbose: bool = False) -> int:
    repo_root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(repo_root))
    sys.path.insert(0, str(repo_root / "Instrumentation"))
    sys.path.insert(0, str(repo_root / "Operators"))

    try:
        from Instrumentation.operator_graph_validation import validate_operator_graph
    except ImportError:
        from operator_graph_validation import validate_operator_graph

    dag_path = _resolve_dag(args.target)
    print(f"Validating operator graph from: {dag_path}")

    output_prefix = args.output_prefix
    report = validate_operator_graph(
        str(dag_path),
        output_prefix=output_prefix,
        psnr_threshold=args.psnr_threshold,
        ablation_margin=args.ablation_margin,
        do_ablation=not args.no_ablation,
        gt_parity_margin=args.gt_parity_margin,
        check_gt_parity=not args.no_gt_parity,
        verbose=True,
    )

    verdict = report.get("verdict", "FAIL")
    print()
    print(f"Verdict: {verdict}")
    for r in report.get("verdict_reasons", []):
        print(f"  - {r}")
    print(f"Report (JSON): {report.get('report_json')}")
    print(f"Report (MD):   {report.get('report_md')}")

    if verdict == "PASS":
        return 0
    if verdict.startswith("PASS") and not args.strict:
        # PASS (structural-only) without --strict is treated as success.
        return 0
    return 1
