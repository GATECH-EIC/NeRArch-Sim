#!/usr/bin/env python3
"""
NeRArchSim CLI - Main Entry Point
"""

import argparse
import sys
import os
from pathlib import Path

def _import_command(name):
    """Lazy-import a command runner to avoid pulling heavy deps for unrelated commands."""
    mod_name = f"{name}_cmd"
    try:
        mod = __import__(f"CLI.commands.{mod_name}", fromlist=[f"run_{mod_name.replace('_cmd', '')}_command"])
    except ImportError:
        sys.path.insert(0, os.path.dirname(__file__))
        mod = __import__(f"commands.{mod_name}", fromlist=[f"run_{mod_name.replace('_cmd', '')}_command"])
    return getattr(mod, f"run_{name}_command")

def create_parser():
    """Create the main argument parser with subcommands."""
    parser = argparse.ArgumentParser(
        prog='nerarch_sim',
        description='NeRArchSim - Neural Rendering Accelerator Simulator',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  nerarch_sim analyze execution_dag.pkl results/ --hardware icarus_config.json
  nerarch_sim map execution_dag.pkl hardware_config.json -o mapped.json
  nerarch_sim schedule mapped.json -o schedule.json  
  nerarch_sim report schedule.json -o report.html
  nerarch_sim topo output_icarus_ppa

For more help on a specific command:
  nerarch_sim <command> --help
        """
    )
    
    parser.add_argument('--version', action='version', version='%(prog)s 1.0.0')
    parser.add_argument('-v', '--verbose', action='store_true', 
                       help='Enable verbose output')
    
    # Create subparsers for commands
    subparsers = parser.add_subparsers(dest='command', help='Available commands')
    subparsers.required = True
    
    # Analyze command (unified pipeline)
    analyze_parser = subparsers.add_parser('analyze', help='Complete end-to-end analysis from DAG to report')
    analyze_parser.add_argument('dag_file', help='Path to execution DAG file (.pkl)')
    analyze_parser.add_argument('output_dir', help='Output directory for all results')
    analyze_parser.add_argument('--hardware', help='Hardware configuration file (default: icarus_config.json)')
    analyze_parser.add_argument('--optimization-config', help='Optimization config JSON (required when optimizations are enabled)')
    analyze_parser.add_argument('--no-visuals', action='store_true', help='Skip copying/embedding visualization images')
    analyze_parser.add_argument('--report-format', choices=['html', 'json', 'text'], default='html', help='Report format to generate')
    analyze_parser.add_argument('--basic-parser', action='store_true', help='Skip full /Operators transform; use enhanced/basic parser')
    analyze_parser.add_argument('--no-ppa', action='store_true', help='Skip PPA estimation during scheduling')
    analyze_parser.add_argument('--reuse-op-cache', action='store_true', help='Reuse cached operator scheduling durations by signature')
    analyze_parser.add_argument('--alpha', type=float, default=None, help='DAGS successor-count weight (system-level scheduler)')
    analyze_parser.add_argument('--beta', type=float, default=None, help='DAGS critical-resource weight (system-level scheduler)')
    analyze_parser.add_argument('--no-topology', action='store_true', help='Skip interactive topology HTML generation')
    # Optional: plot DOT subgraph into visuals
    analyze_parser.add_argument('--plot-dot-subgraph', action='store_true', help='Also extract and render a DOT subgraph cluster into the output visuals directory')
    analyze_parser.add_argument('--dot', dest='dot_path', default=None, help='Path to grouped DOT file (e.g., execution_dag_grouped.dot)')
    analyze_parser.add_argument('--cluster-index', dest='cluster_index', default=None, help='Cluster selector: index (0,1,2), name (coarse|fine|other), or name:index (e.g., coarse:0)')
    analyze_parser.add_argument('--subgraph-out-prefix', dest='subgraph_out_prefix', default='execution_dag_component', help='Output filename prefix for subgraph images (within visuals/)')
    
    # Map command
    map_parser = subparsers.add_parser('map', help='Map operators to hardware units')
    map_parser.add_argument('execution_dag', help='Path to execution DAG file (.pkl)')
    map_parser.add_argument('hardware_config', help='Path to hardware configuration file (.json)')
    map_parser.add_argument('-o', '--output', help='Output file for mapped IR (default: mapped_ir.json)')
    map_parser.add_argument('--basic-parser', action='store_true', help='Skip full /Operators transform; use enhanced/basic parser')
    
    # Schedule command
    schedule_parser = subparsers.add_parser('schedule', help='Schedule operators on hardware units')
    schedule_parser.add_argument('mapped_ir', help='Path to mapped IR file (.json)')
    schedule_parser.add_argument('-o', '--output', help='Output file for execution schedule (default: schedule.json)')
    schedule_parser.add_argument('--hardware', help='Hardware configuration file (.json). If omitted, attempts to infer from mapped IR.')
    schedule_parser.add_argument('--optimization-config', help='Optimization config JSON (required when optimizations are enabled)')
    schedule_parser.add_argument('--no-ppa', action='store_true', help='Skip PPA estimation to speed up run')
    schedule_parser.add_argument('--reuse-op-cache', action='store_true', help='Reuse cached operator scheduling durations by signature')
    schedule_parser.add_argument('--alpha', type=float, default=None, help='DAGS successor-count weight (default 0.6)')
    schedule_parser.add_argument('--beta', type=float, default=None, help='DAGS critical-resource weight (default 0.4)')
    
    # Report command  
    report_parser = subparsers.add_parser('report', help='Generate PPA analysis reports')
    report_parser.add_argument('schedule', help='Path to execution schedule file (.json)')
    report_parser.add_argument('-o', '--output', help='Output file for report (default: report.html)')
    report_parser.add_argument('--format', choices=['html', 'json', 'text'], default='html')

    # Topology viewer command
    topo_parser = subparsers.add_parser('topo', help='Generate interactive topology/utilization viewer from analysis output')
    topo_parser.add_argument('analysis_dir', help='Analysis directory (e.g., output_icarus_ppa)')
    topo_parser.add_argument('-o', '--output', help='Output HTML path (default: <analysis_dir>/reports/topology_view.html)')
    topo_parser.add_argument('--hardware', help='Optional hardware config override')
    topo_parser.add_argument('--paper', action='store_true', help='(default behavior, kept for compatibility)')

    # Validate command (operator-graph validation: structural + PSNR + ablation)
    validate_parser = subparsers.add_parser('validate', help='Validate the captured operator graph (structural + replay PSNR + ablation)')
    validate_parser.add_argument('target', help='Path to a traced DAG (.pkl) or a directory containing execution_dag.pkl')
    validate_parser.add_argument('-o', '--output-prefix', default=None, help='Report output prefix (default: <dag_dir>/operator_graph_validation_report)')
    validate_parser.add_argument('--psnr-threshold', type=float, default=35.0, help='Min forced-recompute PSNR in dB to PASS (default: 35)')
    validate_parser.add_argument('--ablation-margin', type=float, default=10.0, help='Min per-stage PSNR drop in dB to PASS (default: 10)')
    validate_parser.add_argument('--gt-parity-margin', type=float, default=1.0, help='Max allowed dB gap between replay-vs-GT and nerfstudio-vs-GT PSNR (default: 1.0)')
    validate_parser.add_argument('--no-gt-parity', action='store_true', help='Report ground-truth PSNR but do not gate the verdict on GT parity')
    validate_parser.add_argument('--no-ablation', action='store_true', help='Skip stage-ablation sensitivity tests')
    validate_parser.add_argument('--strict', action='store_true', help='Treat structural-only (no capture) results as FAIL')

    # GUI command (interactive web interface)
    gui_parser = subparsers.add_parser('gui', help='Launch the interactive web GUI (FastAPI + React)')
    gui_parser.add_argument('--host', default='127.0.0.1', help='Bind host (default: 127.0.0.1)')
    gui_parser.add_argument('--port', type=int, default=8000, help='Bind port (default: 8000)')
    gui_parser.add_argument('--build', action='store_true', help='Build the frontend (npm install + build) before launching')
    gui_parser.add_argument('--reload', action='store_true', help='Enable uvicorn auto-reload (development)')

    return parser


def run_gui_command(args, verbose: bool = False):
    """Launch the interactive web GUI."""
    import subprocess
    repo_root = Path(__file__).resolve().parents[1]
    frontend = repo_root / 'WebApp' / 'frontend'

    if args.build:
        if not (frontend / 'node_modules').exists():
            print('Installing frontend dependencies (npm install)...')
            rc = subprocess.call(['npm', 'install'], cwd=str(frontend))
            if rc != 0:
                print('Error: npm install failed', file=sys.stderr)
                return 1
        print('Building frontend (npm run build)...')
        rc = subprocess.call(['npm', 'run', 'build'], cwd=str(frontend))
        if rc != 0:
            print('Error: frontend build failed', file=sys.stderr)
            return 1

    try:
        import uvicorn
    except ImportError:
        print('Error: uvicorn not installed. Run: pip install fastapi "uvicorn[standard]" python-multipart',
              file=sys.stderr)
        return 1

    # Ensure repo + C++ build dir are importable by the server process.
    sys.path.insert(0, str(repo_root))
    sys.path.insert(0, str(repo_root / 'build' / 'Scheduler' / 'cpp'))

    print(f'NeRArch-Sim GUI: http://{args.host}:{args.port}')
    if not (frontend / 'dist').exists():
        print('Note: frontend not built yet; run with --build for the full UI.')
    uvicorn.run('WebApp.backend.app:app', host=args.host, port=args.port,
                reload=args.reload, app_dir=str(repo_root))
    return 0

def main():
    """Main CLI entry point."""
    parser = create_parser()
    args = parser.parse_args()
    
    if args.verbose:
        import logging
        logging.basicConfig(level=logging.INFO, format='%(levelname)s: %(message)s')
    
    try:
        if args.command == 'gui':
            return run_gui_command(args, verbose=args.verbose)
        elif args.command in ('analyze', 'map', 'schedule', 'report', 'topo', 'validate'):
            runner = _import_command(args.command)
            return runner(args, verbose=args.verbose)
        else:
            parser.error(f"Unknown command: {args.command}")
    
    except KeyboardInterrupt:
        print("\nOperation cancelled by user", file=sys.stderr)
        return 1
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        if args.verbose:
            import traceback
            traceback.print_exc()
        return 1
    
    return 0

if __name__ == '__main__':
    sys.exit(main())
