#!/usr/bin/env python3
"""
Interactive topology/utilization viewer generation.
"""

from __future__ import annotations

import json
from pathlib import Path


def _tensor_bytes(desc_list):
    total = 0
    for t in (desc_list or []):
        shp = (t or {}).get("shape", []) or []
        elems = 1
        for d in shp:
            try:
                elems *= int(d)
            except Exception:
                elems *= 1
        total += max(1, elems) * 4
    return int(total)


def _norm_op_type(t: str) -> str:
    u = str(t or "UNKNOWN").upper()
    if u == "BLENDING":
        return "VOLUME_RENDERING"
    return u


def _resolve_hardware_config(args, analysis_dir: Path, mapped_data: dict) -> Path:
    project_root = Path(__file__).parent.parent.parent
    if getattr(args, "hardware", None):
        h = Path(args.hardware)
        if not h.is_absolute():
            h = (project_root / h).resolve()
        return h

    rel_json = analysis_dir / "reports" / "memory_relationships.json"
    if rel_json.exists():
        try:
            r = json.loads(rel_json.read_text())
            hp = Path(r.get("hardware_config", ""))
            if hp:
                if not hp.is_absolute():
                    hp = (project_root / hp).resolve()
                return hp
        except Exception:
            pass

    accel = str(mapped_data.get("accelerator_name", "icarus")).lower()
    return (project_root / "Hardware" / "examples" / "hardware_configs" / f"{accel}_config.json").resolve()


def _fmt_bytes_short(v):
    n = float(v or 0)
    if n >= 1024*1024*1024:
        return f"{n/(1024*1024*1024):.1f} GB"
    if n >= 1024*1024:
        return f"{n/(1024*1024):.1f} MB"
    if n >= 1024:
        return f"{n/1024:.1f} KB"
    return f"{int(n)} B"


def _generate_paper_figure(payload, hw, out_path, verbose):
    """Generate a paper-quality interactive topology viewer."""
    import html as html_mod

    accel_name = hw.get("accelerator_name", "Accelerator")
    hw_modules_cfg = hw.get("hardware_modules", {}) or {}
    sram_blocks_cfg = hw.get("sram_blocks", []) or []
    mh = hw.get("memory_hierarchy", {}) or {}

    sram_cfg_by_id = {}
    for blk in sram_blocks_cfg:
        sid = str(blk.get("id") or blk.get("name") or "")
        if sid:
            sram_cfg_by_id[sid] = blk

    hierarchy_cfg = []
    if isinstance(mh.get("levels"), list):
        for lv in mh["levels"]:
            hierarchy_cfg.append(lv)
    else:
        if "l1_cache" in mh:
            cfg = dict(mh["l1_cache"]); cfg["name"] = "L1 Cache"; hierarchy_cfg.append(cfg)
        if "l2_cache" in mh:
            cfg = dict(mh["l2_cache"]); cfg["name"] = "L2 Cache"; hierarchy_cfg.append(cfg)
        if "main_memory" in mh:
            cfg = dict(mh["main_memory"]); cfg["name"] = "DRAM"; cfg["is_dram"] = True; hierarchy_cfg.append(cfg)

    topo_meta = {
        "accel_name": accel_name,
        "hw_modules_cfg": {k: {"module_type": v.get("module_type",""), "performance": v.get("performance",{})} for k,v in hw_modules_cfg.items()},
        "sram_cfg": sram_cfg_by_id,
        "hierarchy_cfg": hierarchy_cfg,
    }

    payload_json = json.dumps(payload, separators=(",", ":"))
    meta_json = json.dumps(topo_meta, separators=(",", ":"))

    escaped_accel = html_mod.escape(accel_name)

    interactive_html = f"""<!doctype html>
<html><head><meta charset="utf-8"/>
<title>{escaped_accel} Memory Topology</title>
<style>
:root {{ --bg:#f6f8fc; --ink:#223046; --muted:#60708a; }}
body {{ font-family:Arial,Helvetica,sans-serif; margin:0; padding:12px; background:#fff; color:var(--ink); }}
.row {{ display:flex; gap:12px; align-items:stretch; }}
.panel {{ border:1px solid #d9e1ef; border-radius:10px; padding:10px; background:#fff; box-shadow:0 4px 12px rgba(20,36,70,0.08); display:flex; flex-direction:column; }}
#left {{ width:26%; min-width:220px; }}
#right {{ flex:1; }}
select {{ width:100%; border:1px solid #c8d3e8; border-radius:6px; padding:4px 6px; font-family:monospace; font-size:11px; }}
#opSelect {{ flex:1; min-height:100px; }}
.ctrlRow {{ display:flex; gap:5px; flex-wrap:wrap; margin:6px 0; align-items:center; }}
.ctrlRow input {{ border:1px solid #c8d3e8; border-radius:6px; padding:4px 6px; min-width:100px; font-size:11px; }}
.ctrlRow button {{ border:1px solid #b8c7e2; border-radius:6px; background:#f6f9ff; color:#26405f; padding:3px 7px; cursor:pointer; font-size:11px; }}
.ctrlRow button:hover {{ background:#eaf1ff; }}
pre {{ white-space:pre-wrap; word-break:break-word; font-size:11px; border:1px solid #e2e8f3; border-radius:6px; padding:6px; background:#f9fbff; flex:1; min-height:60px; overflow:auto; }}
#svgWrap {{ width:100%; overflow:auto; border:1px solid #dce5f4; border-radius:8px; background:#fff; }}
.muted {{ color:var(--muted); font-size:11px; }}
</style></head>
<body>
<div class="row">
  <div class="panel" id="left">
    <div><b>Select operator</b></div>
    <div class="ctrlRow">
      <input id="opFilter" placeholder="Filter op_id / type / hw"/>
      <button id="filterBtn">Filter</button>
      <button id="clearBtn">Clear</button>
    </div>
    <div class="ctrlRow">
      <button id="prevBtn">Prev</button>
      <button id="nextBtn">Next</button>
      <button id="firstBtn">First</button>
      <button id="lastBtn">Last</button>
    </div>
    <div class="muted" id="opPos">-</div>
    <select id="opSelect" size="14"></select>
    <hr/>
    <div><b>Operator details</b></div>
    <pre id="details">Select an operator</pre>
  </div>
  <div class="panel" id="right">
    <div id="svgWrap"></div>
  </div>
</div>
<script>
const DATA = {payload_json};
const META = {meta_json};

const NS = 'http://www.w3.org/2000/svg';
const svgWrap = document.getElementById('svgWrap');
const opSelect = document.getElementById('opSelect');
const details = document.getElementById('details');
const opPos = document.getElementById('opPos');

function fmtBytes(v) {{
  const n = Number(v||0);
  if(n>=1073741824) return (n/1073741824).toFixed(1)+' GB';
  if(n>=1048576) return (n/1048576).toFixed(1)+' MB';
  if(n>=1024) return (n/1024).toFixed(1)+' KB';
  return Math.round(n)+' B';
}}

const modIds = DATA.modules.map(m=>m.id);
const sramIds = DATA.sram.map(s=>s.id);
const hierIds = DATA.hierarchy;
const links = DATA.links;
const hwUtil = DATA.hw_util;
const edgeStats = DATA.edge_stats;

const aggMS = {{}};
(edgeStats.module_to_sram||[]).forEach(e => {{
  const k = e.src+'|'+e.dst+'|'+e.mode;
  aggMS[k] = (aggMS[k]||0) + Number(e.bytes||0);
}});
const aggSD = {{}};
(edgeStats.sram_to_dram||[]).forEach(e => {{
  aggSD[e.src] = (aggSD[e.src]||0) + Number(e.bytes||0);
}});
const maxMS = Math.max(1, ...Object.values(aggMS));
const maxSD = Math.max(1, ...Object.values(aggSD));

const nodeH=48, colW=200, colGap=90, padTop=60, padBot=20, padL=24, padR=16;
const nRows = Math.max(modIds.length, sramIds.length, hierIds.length, 1);
const svgH = padTop + nRows*(nodeH+8) + padBot;
const svgW = padL + 3*colW + 2*colGap + padR;
const colX = [padL+colW/2, padL+colW+colGap+colW/2, padL+2*(colW+colGap)+colW/2];

function yPos(items) {{
  const n=items.length; if(!n) return {{}};
  const usable=svgH-padTop-padBot;
  if(n===1) return {{[items[0]]: padTop+usable/2}};
  const sp=usable/(n-1);
  const out={{}};
  items.forEach((id,i)=>out[id]=Math.round(padTop+i*sp));
  return out;
}}
const yMod=yPos(modIds), ySram=yPos(sramIds), yHier=yPos(hierIds);

const normBindings = {{}};
const mb = (function() {{
  const raw = {payload_json}; // re-parse for memory_bindings is not in DATA; use links instead
  return null;
}})();

function draw(op) {{
  svgWrap.innerHTML = '';
  const svg = document.createElementNS(NS,'svg');
  svg.setAttribute('width', String(svgW));
  svg.setAttribute('height', String(svgH));
  svg.setAttribute('font-family','Arial,Helvetica,sans-serif');
  svg.style.minWidth = svgW+'px';
  svgWrap.appendChild(svg);

  function el(tag,attrs,parent) {{
    const e=document.createElementNS(NS,tag);
    for(const[k,v] of Object.entries(attrs||{{}})) e.setAttribute(k,v);
    (parent||svg).appendChild(e); return e;
  }}
  function txt(x,y,text,attrs) {{
    const t=el('text',{{x:String(x),y:String(y),...(attrs||{{}})}});
    t.textContent=text; return t;
  }}

  el('rect',{{width:svgW,height:svgH,fill:'#ffffff'}});
  txt(svgW/2,24,META.accel_name+' — Memory Topology',{{'text-anchor':'middle','font-size':'16','font-weight':'bold',fill:'#1a2744'}});
  txt(colX[0],padTop-16,'Hardware Modules',{{'text-anchor':'middle','font-size':'12','font-weight':'bold',fill:'#2c5282'}});
  txt(colX[1],padTop-16,'SRAM Blocks',{{'text-anchor':'middle','font-size':'12','font-weight':'bold',fill:'#974706'}});
  txt(colX[2],padTop-16,'Memory Hierarchy',{{'text-anchor':'middle','font-size':'12','font-weight':'bold',fill:'#276749'}});

  const boundRead = new Set((op&&op.bindings) ? (op.bindings.read||[]) : []);
  const boundWrite = new Set((op&&op.bindings) ? (op.bindings.write||[]) : []);
  const opHw = op ? op.hw_unit : '';
  const opEdgeMap = {{}};
  (op&&op.edge_stats||[]).forEach(es => {{ opEdgeMap[es.src+'|'+es.dst+'|'+es.mode] = es.bytes||0; }});

  // Module -> SRAM edges
  for(const l of links) {{
    const src=l.src, dst=l.dst, mode=l.mode;
    if(!(src in yMod) || !(dst in ySram)) continue;
    const k = src+'|'+dst+'|'+mode;
    const aggB = aggMS[k]||0;
    const opB = Number(opEdgeMap[k]||0);
    const isActive = op && src===opHw && ((mode==='read'&&boundRead.has(dst))||(mode==='write'&&boundWrite.has(dst)));
    const norm = Math.min(1, aggB/maxMS);
    let color = mode==='read'?'#3182ce':'#e53e3e';
    let w = isActive ? 2+5*Math.min(1, opB/Math.max(1,aggB)) : 1+5*norm;
    let alpha = isActive ? 0.95 : 0.2;
    const x1=colX[0]+colW/2, x2=colX[1]-colW/2, y1=yMod[src], y2=ySram[dst];
    el('line',{{x1,y1,x2,y2,stroke:color,'stroke-width':w.toFixed(1),'stroke-opacity':alpha.toFixed(2)}});
    if(isActive && opB>0) {{
      const mx=(x1+x2)/2, my=(y1+y2)/2+(mode==='read'?-7:7);
      el('rect',{{x:mx-36,y:my-7,width:72,height:14,rx:3,fill:'white',stroke:'#ddd','stroke-width':'0.5',opacity:'0.92'}});
      txt(mx,my+3,fmtBytes(opB),{{'text-anchor':'middle','font-size':'8',fill:'#333'}});
    }} else if(!op && aggB>0) {{
      const mx=(x1+x2)/2, my=(y1+y2)/2+(mode==='read'?-7:7);
      el('rect',{{x:mx-36,y:my-7,width:72,height:14,rx:3,fill:'white',stroke:'#ddd','stroke-width':'0.5',opacity:'0.92'}});
      txt(mx,my+3,fmtBytes(aggB),{{'text-anchor':'middle','font-size':'8',fill:'#333'}});
    }}
  }}

  // SRAM -> DRAM edges
  const lastH = hierIds[hierIds.length-1];
  for(const sid of sramIds) {{
    const aggB = aggSD[sid]||0;
    const isActive = op && (boundRead.has(sid)||boundWrite.has(sid));
    const norm = Math.min(1, aggB/maxSD);
    const w = 1+4*norm;
    if(lastH && sid in ySram && lastH in yHier) {{
      const x1=colX[1]+colW/2, y1=ySram[sid], x2=colX[2]-colW/2, y2=yHier[lastH];
      el('line',{{x1,y1,x2,y2,
        stroke:'#805ad5','stroke-width':w.toFixed(1),'stroke-opacity': isActive?'0.85':'0.2'
      }});
      if(aggB>0 && (!op || isActive)) {{
        const mx=(x1+x2)/2, my=(y1+y2)/2;
        el('rect',{{x:mx-36,y:my-7,width:72,height:14,rx:3,fill:'white',stroke:'#ddd','stroke-width':'0.5',opacity:'0.92'}});
        txt(mx,my+3,fmtBytes(aggB),{{'text-anchor':'middle','font-size':'8',fill:'#6b46c1'}});
      }}
    }}
  }}

  // Hierarchy arrows
  for(let i=0;i<hierIds.length-1;i++) {{
    const h1=hierIds[i],h2=hierIds[i+1];
    if(h1 in yHier && h2 in yHier) {{
      const y1=yHier[h1]+nodeH/2, y2=yHier[h2]-nodeH/2, x=colX[2];
      el('line',{{x1:x,y1,x2:x,y2,stroke:'#a0aec0','stroke-width':'1.5','stroke-dasharray':'4,3'}});
      el('polygon',{{points:`${{x-4}},${{y2-6}} ${{x+4}},${{y2-6}} ${{x}},${{y2}}`,fill:'#a0aec0'}});
    }}
  }}

  // Module nodes
  for(const mid of modIds) {{
    const y=yMod[mid], util=hwUtil[mid]||0;
    const mc=META.hw_modules_cfg[mid]||{{}};
    const mtype=(mc.module_type||'').replace(/_/g,' ');
    const perf=mc.performance||{{}};
    const isSel = op && mid===opHw;
    el('rect',{{x:colX[0]-colW/2,y:y-nodeH/2,width:colW,height:nodeH,rx:8,
      fill:isSel?'#dbeafe':'#ebf4ff',stroke:isSel?'#1d4ed8':'#3182ce','stroke-width':isSel?'2':'1.2'}});
    txt(colX[0],y-10,mid,{{'text-anchor':'middle','font-size':'11','font-weight':'bold',fill:'#1a365d'}});
    txt(colX[0],y+4,(mtype?mtype+' | ':'')+'util '+(util*100).toFixed(1)+'%',
      {{'text-anchor':'middle','font-size':'9',fill:'#4a5568'}});
    const det=[];
    if(perf.latency_cycles) det.push('lat='+perf.latency_cycles+'cyc');
    if(perf.throughput_ops_per_cycle) det.push('thru='+perf.throughput_ops_per_cycle+'op/cyc');
    if(det.length) txt(colX[0],y+16,det.join(' | '),{{'text-anchor':'middle','font-size':'8',fill:'#718096'}});
  }}

  // SRAM nodes
  for(const sid of sramIds) {{
    const y=ySram[sid];
    const cfg=META.sram_cfg[sid]||{{}};
    const isActive = op && (boundRead.has(sid)||boundWrite.has(sid));
    el('rect',{{x:colX[1]-colW/2,y:y-nodeH/2,width:colW,height:nodeH,rx:8,
      fill:isActive?'#fefce8':'#fefcf0',stroke:isActive?'#b45309':'#d69e2e','stroke-width':isActive?'2':'1.2'}});
    const dn = sid.length<26 ? sid.replace(/_/g,' ') : sid.substring(0,24)+'..';
    txt(colX[1],y-12,dn,{{'text-anchor':'middle','font-size':'10','font-weight':'bold',fill:'#744210'}});
    const sk=cfg.size_kb||'?', bk=cfg.banks||'?', rp=cfg.read_ports||cfg.ports||'?', wp=cfg.write_ports||'?';
    txt(colX[1],y+2,sk+' KB | '+bk+' banks | R:'+rp+'/W:'+wp+' ports',{{'text-anchor':'middle','font-size':'9',fill:'#975a16'}});
    const bwP=[];
    if(cfg.read_bw_gbps||cfg.bank_bw_gbps) bwP.push('R:'+(cfg.read_bw_gbps||cfg.bank_bw_gbps));
    if(cfg.write_bw_gbps) bwP.push('W:'+cfg.write_bw_gbps);
    if(bwP.length) txt(colX[1],y+14,bwP.join(' | ')+' GB/s',{{'text-anchor':'middle','font-size':'8',fill:'#b7791f'}});
  }}

  // Hierarchy nodes
  hierIds.forEach((hid,i) => {{
    const y=yHier[hid];
    const cfg=META.hierarchy_cfg[i]||{{}};
    const name=cfg.name||hid;
    const isDram=!!cfg.is_dram;
    el('rect',{{x:colX[2]-colW/2,y:y-nodeH/2,width:colW,height:nodeH,rx:8,
      fill:isDram?'#e6fffa':'#f0fff4',stroke:'#38a169','stroke-width':'1.2'}});
    txt(colX[2],y-10,String(name),{{'text-anchor':'middle','font-size':'11','font-weight':'bold',fill:'#22543d'}});
    const det=[];
    if(cfg.latency_cycles) det.push('lat='+cfg.latency_cycles+'cyc');
    if(cfg.bandwidth_gbps) det.push('bw='+cfg.bandwidth_gbps+'GB/s');
    const hr=cfg.hit_rate||cfg.hit_probability||0;
    if(Number(hr)>0) det.push('hit='+(Number(hr)*100).toFixed(0)+'%');
    const sz=cfg.size_kb||cfg.size_gb||'';
    if(sz) det.push(sz+(isDram?'GB':'KB'));
    if(det.length) txt(colX[2],y+4,det.join(' | '),{{'text-anchor':'middle','font-size':'9',fill:'#2f855a'}});
  }});

  // Legend — top-left, below title
  const ly=30;
  el('line',{{x1:padL,y1:ly,x2:padL+24,y2:ly,stroke:'#3182ce','stroke-width':'2.5'}});
  txt(padL+28,ly+4,'Read path',{{'font-size':'9',fill:'#4a5568'}});
  el('line',{{x1:padL+90,y1:ly,x2:padL+114,y2:ly,stroke:'#e53e3e','stroke-width':'2.5'}});
  txt(padL+118,ly+4,'Write path',{{'font-size':'9',fill:'#4a5568'}});
  el('line',{{x1:padL+186,y1:ly,x2:padL+210,y2:ly,stroke:'#805ad5','stroke-width':'2.5'}});
  txt(padL+214,ly+4,'SRAM\\u2192DRAM',{{'font-size':'9',fill:'#4a5568'}});
  txt(svgW-padR,svgH-10,'Generated by NeRArch-Sim',{{'text-anchor':'end','font-size':'8',fill:'#a0aec0'}});
}}

// --- Interactive controls ---
const allOps = DATA.ops||[];
let viewOps = allOps.slice();
let curIdx = 0;

function setPos() {{
  opPos.textContent = 'index '+curIdx+' / '+Math.max(0,viewOps.length-1)+' (view='+viewOps.length+', total='+allOps.length+')';
}}

function populateSelect(targetId) {{
  opSelect.innerHTML='';
  if(!viewOps.length) {{ details.textContent='No operators match filter.'; setPos(); draw(null); return; }}
  if(targetId) {{ const i=viewOps.findIndex(x=>x.op_id===targetId); curIdx=i>=0?i:0; }}
  else curIdx=Math.max(0,Math.min(curIdx,viewOps.length-1));
  const frag=document.createDocumentFragment();
  viewOps.forEach(op => {{
    const o=document.createElement('option');
    o.value=op.op_id;
    o.textContent=op.op_id+' | '+op.op_type+' | hw='+op.hw_unit+' | dur='+op.duration;
    frag.appendChild(o);
  }});
  opSelect.appendChild(frag);
  opSelect.selectedIndex=curIdx;
  showOp();
}}

function showOp() {{
  if(!viewOps.length) return;
  curIdx=Math.max(0,Math.min(curIdx,viewOps.length-1));
  const op=viewOps[curIdx];
  opSelect.selectedIndex=curIdx;
  draw(op);
  details.textContent=JSON.stringify(op,null,2);
  setPos();
}}

opSelect.addEventListener('change',()=>{{ curIdx=opSelect.selectedIndex; showOp(); }});
document.getElementById('filterBtn').addEventListener('click',()=>{{
  const q=(document.getElementById('opFilter').value||'').trim().toLowerCase();
  viewOps=q ? allOps.filter(o=>o.op_id.toLowerCase().includes(q)||o.op_type.toLowerCase().includes(q)||o.hw_unit.toLowerCase().includes(q)) : allOps.slice();
  curIdx=0; populateSelect();
}});
document.getElementById('clearBtn').addEventListener('click',()=>{{
  document.getElementById('opFilter').value=''; viewOps=allOps.slice(); curIdx=0; populateSelect();
}});
document.getElementById('prevBtn').addEventListener('click',()=>{{ curIdx=Math.max(0,curIdx-1); showOp(); }});
document.getElementById('nextBtn').addEventListener('click',()=>{{ curIdx=Math.min(viewOps.length-1,curIdx+1); showOp(); }});
document.getElementById('firstBtn').addEventListener('click',()=>{{ curIdx=0; showOp(); }});
document.getElementById('lastBtn').addEventListener('click',()=>{{ curIdx=viewOps.length-1; showOp(); }});
document.addEventListener('keydown',(e)=>{{
  if(e.key==='ArrowDown'||e.key==='j'){{ curIdx=Math.min(viewOps.length-1,curIdx+1); showOp(); }}
  else if(e.key==='ArrowUp'||e.key==='k'){{ curIdx=Math.max(0,curIdx-1); showOp(); }}
}});

if(allOps.length) populateSelect(); else draw(null);
</script>
</body></html>"""

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(interactive_html, encoding="utf-8")
    if verbose:
        print(f"Interactive paper topology generated: {out_path}")
    print(f"Topology figure: {out_path}")
    return 0


def run_topo_command(args, verbose: bool = False):
    """
    Generate interactive topology/utilization HTML from analysis outputs.
    """
    try:
        analysis_dir = Path(args.analysis_dir)
        if not analysis_dir.exists():
            raise FileNotFoundError(f"Analysis directory not found: {analysis_dir}")

        mapped_path = analysis_dir / "mapping" / "mapped_ir.json"
        sched_path = analysis_dir / "scheduling" / "scheduled_ir.json"
        if not mapped_path.exists() or not sched_path.exists():
            raise FileNotFoundError("Expected mapping/scheduling outputs not found under analysis directory")

        mapped_data = json.loads(mapped_path.read_text())
        sched_data = json.loads(sched_path.read_text())
        hw_path = _resolve_hardware_config(args, analysis_dir, mapped_data)
        if not hw_path.exists():
            raise FileNotFoundError(f"Hardware config not found: {hw_path}")
        hw = json.loads(hw_path.read_text())

        nodes = (mapped_data.get("mapped_ir", {}) or {}).get("nodes", {}) or {}
        entries = (sched_data.get("system_schedule", {}) or {}).get("entries", []) or []
        total_cycles = int((sched_data.get("system_schedule", {}) or {}).get("total_cycles", 0) or 0)
        freq_mhz = float((sched_data.get("derived_metrics", {}) or {}).get("target_frequency_mhz", 0.0) or 0.0)
        if freq_mhz <= 0:
            freq_mhz = float(((hw.get("system_specifications", {}) or {}).get("target_frequency_mhz", 0.0) or 0.0))
        if freq_mhz <= 0:
            freq_mhz = 1000.0

        entry_by_id = {str(e.get("op_id")): e for e in entries}

        # Hardware utilization metrics:
        # - busy_ratio: merged occupied timeline / total cycles (bounded, physical)
        # - load_ratio: sum(duration) / total cycles (can exceed 100% with overlap/pipelining)
        hw_active = {}
        hw_intervals = {}
        for e in entries:
            hu = str(e.get("hw_unit", "unknown"))
            s = int(e.get("start_cycle", 0) or 0)
            d = int(e.get("duration", 0) or 0)
            hw_active[hu] = hw_active.get(hu, 0) + d
            if d > 0:
                hw_intervals.setdefault(hu, []).append((s, s + d))

        hw_counts = {}
        for mod_id, mod in ((hw.get("hardware_modules", {}) or {}).items()):
            hw_counts[str(mod_id)] = int((mod or {}).get("count", 1) or 1)

        def _merged_busy_cycles(ranges):
            if not ranges:
                return 0
            segs = sorted(ranges, key=lambda x: (x[0], x[1]))
            cur_s, cur_e = segs[0]
            busy = 0
            for s, e in segs[1:]:
                if s <= cur_e:
                    cur_e = max(cur_e, e)
                else:
                    busy += max(0, cur_e - cur_s)
                    cur_s, cur_e = s, e
            busy += max(0, cur_e - cur_s)
            return busy

        hw_busy = {k: _merged_busy_cycles(v) for k, v in hw_intervals.items()}
        hw_util = {}
        hw_load = {}
        for k in set(list(hw_active.keys()) + list(hw_busy.keys()) + list(hw_counts.keys())):
            denom = float(total_cycles * max(1, hw_counts.get(k, 1))) if total_cycles > 0 else 0.0
            hw_util[k] = (float(hw_busy.get(k, 0)) / denom) if denom > 0 else 0.0
            hw_load[k] = (float(hw_active.get(k, 0)) / denom) if denom > 0 else 0.0

        # Parse memory bindings
        memory_bindings = (hw.get("memory_bindings", {}) or {})
        norm_bindings = {}
        for op_t, b in memory_bindings.items():
            k = _norm_op_type(op_t)
            if isinstance(b, list):
                ids = [str(x) for x in b if str(x)]
                norm_bindings[k] = {"read": ids, "write": ids}
            elif isinstance(b, dict):
                norm_bindings[k] = {
                    "read": [str(x) for x in (b.get("read", []) or []) if str(x)],
                    "write": [str(x) for x in (b.get("write", []) or []) if str(x)],
                }

        # Topology nodes
        hw_modules = (hw.get("hardware_modules", {}) or {})
        modules_by_type = {}
        module_nodes = []
        for mod_id, mod in hw_modules.items():
            mt = _norm_op_type((mod or {}).get("module_type", "UNKNOWN"))
            modules_by_type.setdefault(mt, []).append(str(mod_id))
            module_nodes.append({"id": str(mod_id), "type": mt})

        sram_nodes = []
        for blk in (hw.get("sram_blocks", []) or []):
            sid = str(blk.get("id") or blk.get("name") or "")
            if sid:
                sram_nodes.append({"id": sid, "unit": blk.get("unit")})

        mh = (hw.get("memory_hierarchy", {}) or {})
        hierarchy_nodes = []
        dram_bw_gbps = 0.0
        if isinstance(mh.get("levels"), list):
            for lv in mh.get("levels", []):
                hierarchy_nodes.append(str(lv.get("name", "MEM")))
                try:
                    if bool(lv.get("is_dram", False)):
                        dram_bw_gbps = max(dram_bw_gbps, float(lv.get("bandwidth_gbps", 0.0) or 0.0))
                except Exception:
                    pass
        else:
            if "l1_cache" in mh:
                hierarchy_nodes.append("L1")
            if "l2_cache" in mh:
                hierarchy_nodes.append("L2")
            if "main_memory" in mh:
                hierarchy_nodes.append("DRAM")
                try:
                    dram_bw_gbps = float(((mh.get("main_memory", {}) or {}).get("bandwidth_gbps", 0.0) or 0.0))
                except Exception:
                    pass
        if not hierarchy_nodes:
            hierarchy_nodes = ["DRAM"]

        # Static links module -> SRAM and SRAM -> hierarchy
        topo_links = []
        for op_t, rw in norm_bindings.items():
            mods = modules_by_type.get(op_t, [])
            for m in mods:
                for sid in rw.get("read", []):
                    topo_links.append({"src": m, "dst": sid, "mode": "read"})
                for sid in rw.get("write", []):
                    topo_links.append({"src": m, "dst": sid, "mode": "write"})
        last_mem = hierarchy_nodes[-1]
        for s in sram_nodes:
            topo_links.append({"src": s["id"], "dst": last_mem, "mode": "upstream"})

        # Filter out hardware modules with no SRAM bindings (e.g., memory_controller)
        linked_modules = {l["src"] for l in topo_links if l["src"] in {m["id"] for m in module_nodes}}
        module_nodes = [m for m in module_nodes if m["id"] in linked_modules]

        # Read per-SRAM traffic from scheduled_ir.json (computed by C++ memory model)
        sched_memory_model = (sched_data.get("derived_metrics", {}) or {}).get("memory_model", {}) or {}
        per_sram_traffic_from_sched = sched_memory_model.get("per_sram_traffic", {}) or {}

        # Per-op records (for interactive selection)
        op_records = []
        edge_stats_module_sram = {}
        total_bytes_all_ops = 0
        for op_id, ninfo in nodes.items():
            op_node = (ninfo or {}).get("op_node", {}) or {}
            attrs = (ninfo or {}).get("attrs", {}) or {}
            ent = entry_by_id.get(str(op_id), {})
            op_type = _norm_op_type(op_node.get("op_type", "UNKNOWN"))
            hw_unit = str((ninfo or {}).get("hw_unit", "unknown"))
            bytes_in = _tensor_bytes(op_node.get("inputs", []))
            bytes_out = _tensor_bytes(op_node.get("outputs", []))
            bindings = norm_bindings.get(op_type, {"read": [], "write": []})
            read_targets = bindings.get("read", []) or []
            write_targets = bindings.get("write", []) or []
            read_per_target = (bytes_in / float(len(read_targets))) if read_targets else 0.0
            write_per_target = (bytes_out / float(len(write_targets))) if write_targets else 0.0

            op_edges = []
            for sid in read_targets:
                op_edges.append({"src": hw_unit, "dst": sid, "mode": "read", "bytes": read_per_target})
                k = (hw_unit, sid, "read")
                edge_stats_module_sram[k] = edge_stats_module_sram.get(k, 0.0) + read_per_target
            for sid in write_targets:
                op_edges.append({"src": hw_unit, "dst": sid, "mode": "write", "bytes": write_per_target})
                k = (hw_unit, sid, "write")
                edge_stats_module_sram[k] = edge_stats_module_sram.get(k, 0.0) + write_per_target

            dur_cycles = int(ent.get("duration", 0) or 0)
            op_dram_util = 0.0
            if dur_cycles > 0 and dram_bw_gbps > 0 and freq_mhz > 0:
                op_time_s = float(dur_cycles) / (freq_mhz * 1e6)
                req_gbps = ((bytes_in + bytes_out) / max(1e-12, op_time_s)) * 8.0 / 1e9
                op_dram_util = req_gbps / dram_bw_gbps

            op_records.append({
                "op_id": str(op_id),
                "op_type": op_type,
                "hw_unit": hw_unit,
                "start_cycle": int(ent.get("start_cycle", 0) or 0),
                "duration": dur_cycles,
                "bytes_in": bytes_in,
                "bytes_out": bytes_out,
                "bytes_total": int(bytes_in + bytes_out),
                "hw_utilization_ratio": hw_util.get(hw_unit, 0.0),
                "hw_load_ratio": hw_load.get(hw_unit, 0.0),
                "bindings": bindings,
                "edge_stats": op_edges,
                "dram_utilization": op_dram_util,
                "attrs": attrs,
            })
            total_bytes_all_ops += int(bytes_in + bytes_out)

        # Use per-SRAM traffic from the C++ memory model (in scheduled_ir.json)
        edge_stats_sram_dram = {}
        for sn in sram_nodes:
            sid = sn["id"]
            sram_entry = per_sram_traffic_from_sched.get(sid, {})
            dram_bytes = float(sram_entry.get("dram_traffic_bytes", 0))
            k2 = (sid, hierarchy_nodes[-1], "upstream")
            edge_stats_sram_dram[k2] = dram_bytes

        op_records.sort(key=lambda x: (x["start_cycle"], x["op_id"]))

        total_time_s = (float(total_cycles) / (freq_mhz * 1e6)) if total_cycles > 0 and freq_mhz > 0 else 0.0
        global_dram_util = 0.0
        if total_time_s > 0 and dram_bw_gbps > 0:
            req_gbps = (float(total_bytes_all_ops) / total_time_s) * 8.0 / 1e9
            global_dram_util = req_gbps / dram_bw_gbps

        edge_stats = {
            "module_to_sram": [
                {"src": k[0], "dst": k[1], "mode": k[2], "bytes": v}
                for k, v in edge_stats_module_sram.items()
            ],
            "sram_to_dram": [
                {"src": k[0], "dst": k[1], "mode": k[2], "bytes": v}
                for k, v in edge_stats_sram_dram.items()
            ],
            "dram_bandwidth_gbps": dram_bw_gbps,
            "global_dram_utilization": global_dram_util,
            "frequency_mhz": freq_mhz,
        }

        payload = {
            "analysis_dir": str(analysis_dir),
            "hardware_config": str(hw_path),
            "total_cycles": total_cycles,
            "modules": module_nodes,
            "sram": sram_nodes,
            "hierarchy": hierarchy_nodes,
            "links": topo_links,
            "ops": op_records,
            "hw_util": hw_util,
            "hw_load": hw_load,
            "edge_stats": edge_stats,
        }

        out_path = Path(args.output) if getattr(args, "output", None) else (analysis_dir / "reports" / "topology_view.html")

        # Always generate the paper-quality figure as the default output
        return _generate_paper_figure(payload, hw, out_path, verbose)

        out_path.parent.mkdir(parents=True, exist_ok=True)
        # Write heavy payload into sidecar JSON so HTML preview stays responsive.
        data_path = out_path.with_name(f"{out_path.stem}.data.json")
        data_path.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
        data_file_name = data_path.name

        html = f"""<!doctype html>
<html>
<head>
  <meta charset="utf-8" />
  <title>NeRArchSim Topology View</title>
  <style>
    :root {{
      --bg: #f6f8fc;
      --panel-bg: #ffffff;
      --panel-br: #d9e1ef;
      --ink: #223046;
      --muted: #60708a;
      --shadow: 0 10px 24px rgba(20, 36, 70, 0.10);
    }}
    body {{
      font-family: Arial, sans-serif;
      margin: 12px;
      overflow-x: auto;
      color: var(--ink);
      background:
        radial-gradient(circle at 10% 0%, #eef4ff 0, transparent 35%),
        radial-gradient(circle at 90% 0%, #f2f0ff 0, transparent 30%),
        var(--bg);
    }}
    .row {{ display: flex; gap: 16px; align-items: flex-start; min-width: 1200px; }}
    .panel {{
      border: 1px solid var(--panel-br);
      border-radius: 12px;
      padding: 12px;
      background: linear-gradient(180deg, #ffffff 0%, #fbfdff 100%);
      box-shadow: var(--shadow);
    }}
    #left {{ width: 32%; }}
    #right {{ width: 66%; }}
    select {{
      width: 100%;
      border: 1px solid #c8d3e8;
      border-radius: 8px;
      padding: 6px 8px;
      background: #ffffff;
      color: var(--ink);
    }}
    #opSelect {{
      height: 320px;
      font-family: monospace;
      font-size: 12px;
    }}
    .ctrlRow {{
      display: flex;
      gap: 6px;
      flex-wrap: wrap;
      margin: 8px 0;
      align-items: center;
    }}
    .ctrlRow input {{
      border: 1px solid #c8d3e8;
      border-radius: 8px;
      padding: 6px 8px;
      min-width: 120px;
    }}
    .ctrlRow button {{
      border: 1px solid #b8c7e2;
      border-radius: 8px;
      background: #f6f9ff;
      color: #26405f;
      padding: 5px 8px;
      cursor: pointer;
    }}
    .ctrlRow button:hover {{ background: #eaf1ff; }}
    pre {{
      white-space: pre-wrap;
      word-break: break-word;
      font-size: 12px;
      border: 1px solid #e2e8f3;
      border-radius: 8px;
      padding: 8px;
      background: #f9fbff;
      max-height: 340px;
      overflow: auto;
    }}
    #svgWrap {{
      width: 100%;
      overflow-x: auto;
      overflow-y: hidden;
      border: 1px solid #dce5f4;
      border-radius: 10px;
      background: linear-gradient(180deg, #f9fbff 0%, #f2f6ff 100%);
    }}
    svg {{
      min-width: 1500px;
      width: 1500px;
      height: 760px;
      border-radius: 10px;
      background:
        linear-gradient(180deg, rgba(255,255,255,0.80) 0%, rgba(245,249,255,0.80) 100%);
    }}
    #timelineWrap {{
      width: 100%;
      overflow-x: auto;
      overflow-y: hidden;
      border: 1px solid #dce5f4;
      border-radius: 10px;
      background: linear-gradient(180deg, #f9fbff 0%, #f2f6ff 100%);
      margin-top: 10px;
    }}
    #timelineSvg {{
      min-width: 1500px;
      width: 1500px;
      height: 320px;
      border-radius: 10px;
      background: linear-gradient(180deg, rgba(255,255,255,0.85) 0%, rgba(244,248,255,0.85) 100%);
    }}
    .label {{ font-size: 12px; text-anchor: middle; dominant-baseline: middle; }}
    .edgeLabel {{ font-size: 10px; fill: #222; text-anchor: middle; dominant-baseline: middle; }}
    .muted {{ color: var(--muted); font-size: 12px; }}
    .legend {{ display: flex; gap: 12px; align-items: center; margin-top: 6px; font-size: 12px; color: #4f607b; }}
    .swatch {{ width: 12px; height: 12px; border-radius: 3px; display: inline-block; border: 1px solid rgba(0,0,0,0.2); }}
  </style>
</head>
<body>
  <h2>Topology / Utilization View</h2>
  <div><b>Analysis:</b> {analysis_dir}</div>
  <div><b>Hardware:</b> {hw_path}</div>
  <div><b>Total cycles:</b> {total_cycles}</div>
  <div><b>DRAM BW:</b> {dram_bw_gbps:.3f} Gb/s | <b>Global DRAM util:</b> {(global_dram_util*100.0):.2f}%</div>
  <br/>
  <div class="row">
    <div class="panel" id="left">
      <div><b>Select operator</b></div>
      <div class="ctrlRow">
        <input id="opFilter" placeholder="Filter by op_id / type / hw" />
        <button id="filterBtn">Filter</button>
        <button id="clearFilterBtn">Clear</button>
      </div>
      <div class="ctrlRow">
        <input id="jumpIndex" type="number" min="0" step="1" placeholder="Jump index" />
        <button id="jumpBtn">Go</button>
        <input id="jumpOpId" placeholder="Jump op_id (e.g., op_1234)" />
        <button id="jumpOpBtn">Go ID</button>
      </div>
      <div class="ctrlRow">
        <button id="firstBtn">First</button>
        <button id="prev1000">-1000</button>
        <button id="prev100">-100</button>
        <button id="prev10">-10</button>
        <button id="prev1">Prev</button>
        <button id="next1">Next</button>
        <button id="next10">+10</button>
        <button id="next100">+100</button>
        <button id="next1000">+1000</button>
        <button id="lastBtn">Last</button>
      </div>
      <div class="muted" id="opPos">index - / -</div>
      <select id="opSelect" size="16"></select>
      <hr/>
      <div><b>Operator details</b></div>
      <pre id="details"></pre>
    </div>
    <div class="panel" id="right">
      <div><b>Hardware + Memory Topology (link thickness ~ data traffic)</b></div>
      <div id="svgWrap"><svg id="svg"></svg></div>
      <div style="margin-top:10px;"><b>Hardware Activity Timeline (selected-op window)</b></div>
      <div class="muted">Read/write bands are inferred from mapped I/O bytes (read at op start, write at op end).</div>
      <div class="legend">
        <span><span class="swatch" style="background:#7fb9ff;"></span> Read</span>
        <span><span class="swatch" style="background:#4a78b8;"></span> Execute</span>
        <span><span class="swatch" style="background:#ff8f8f;"></span> Write</span>
      </div>
      <div id="timelineWrap"><svg id="timelineSvg"></svg></div>
    </div>
  </div>
  <script>
    let DATA = null;
    const DATA_URL = {json.dumps(data_file_name)};
    function boot(dataObj) {{
      DATA = dataObj || {{}};

    const svg = document.getElementById('svg');
    const timelineSvg = document.getElementById('timelineSvg');
    const opSelect = document.getElementById('opSelect');
    const details = document.getElementById('details');
    const opFilter = document.getElementById('opFilter');
    const filterBtn = document.getElementById('filterBtn');
    const clearFilterBtn = document.getElementById('clearFilterBtn');
    const jumpIndex = document.getElementById('jumpIndex');
    const jumpBtn = document.getElementById('jumpBtn');
    const jumpOpId = document.getElementById('jumpOpId');
    const jumpOpBtn = document.getElementById('jumpOpBtn');
    const opPos = document.getElementById('opPos');
    const firstBtn = document.getElementById('firstBtn');
    const lastBtn = document.getElementById('lastBtn');

    function add(tag, attrs, parent, titleText) {{
      const e = document.createElementNS('http://www.w3.org/2000/svg', tag);
      for (const [k,v] of Object.entries(attrs || {{}})) e.setAttribute(k, v);
      if (titleText) {{
        const tt = document.createElementNS('http://www.w3.org/2000/svg', 'title');
        tt.textContent = titleText;
        e.appendChild(tt);
      }}
      (parent || svg).appendChild(e);
      return e;
    }}

    function clearSvg() {{
      while (svg.firstChild) svg.removeChild(svg.firstChild);
    }}
    function clearTimeline() {{
      while (timelineSvg.firstChild) timelineSvg.removeChild(timelineSvg.firstChild);
    }}

    function fmtBytes(v) {{
      const n = Number(v || 0);
      if (n >= 1024*1024*1024) return `${{(n/(1024*1024*1024)).toFixed(2)}} GB`;
      if (n >= 1024*1024) return `${{(n/(1024*1024)).toFixed(2)}} MB`;
      if (n >= 1024) return `${{(n/1024).toFixed(2)}} KB`;
      return `${{Math.round(n)}} B`;
    }}

    function drawEdgeLabel(x1, y1, x2, y2, text, dy=0) {{
      const mx = (x1 + x2) / 2;
      const my = (y1 + y2) / 2 + dy;
      add('rect', {{
        x: mx - 46, y: my - 8, width: 92, height: 16, rx: 4, ry: 4,
        fill: '#ffffff', stroke: '#dddddd', 'stroke-width': 0.8, 'fill-opacity': 0.92
      }});
      add('text', {{x:mx, y:my, class:'edgeLabel'}}, svg).textContent = text;
    }}

    function mergedBusyRatio(intervals, start, end) {{
      if (!intervals.length || end <= start) return 0;
      const clipped = [];
      for (const it of intervals) {{
        const s = Math.max(start, Number(it.start_cycle || 0));
        const e = Math.min(end, Number(it.start_cycle || 0) + Math.max(0, Number(it.duration || 0)));
        if (e > s) clipped.push([s, e]);
      }}
      if (!clipped.length) return 0;
      clipped.sort((a, b) => (a[0] - b[0]) || (a[1] - b[1]));
      let busy = 0;
      let cs = clipped[0][0], ce = clipped[0][1];
      for (let i = 1; i < clipped.length; i++) {{
        const s = clipped[i][0], e = clipped[i][1];
        if (s <= ce) ce = Math.max(ce, e);
        else {{
          busy += Math.max(0, ce - cs);
          cs = s; ce = e;
        }}
      }}
      busy += Math.max(0, ce - cs);
      return busy / Math.max(1, (end - start));
    }}

    function drawTimeline(op) {{
      clearTimeline();
      const modules = DATA.modules.map(m => m.id);
      const W = 1500;
      const leftPad = 220;
      const rightPad = 30;
      const laneH = 26;
      const rowGap = 10;
      const topPad = 28;
      const rowH = laneH;
      const rows = modules.length;
      const H = Math.max(180, topPad + rows * (rowH + rowGap) + 30);
      timelineSvg.setAttribute('height', String(H));

      const selectedStart = Number(op.start_cycle || 0);
      const selectedDur = Math.max(1, Number(op.duration || 0));
      const radius = Math.max(2000, Math.floor(selectedDur * 6));
      const t0 = Math.max(0, selectedStart - radius);
      const t1 = Math.min(Number(DATA.total_cycles || 0), selectedStart + selectedDur + radius);
      const span = Math.max(1, t1 - t0);
      const xOf = (c) => leftPad + ((c - t0) / span) * (W - leftPad - rightPad);

      const defs = document.createElementNS('http://www.w3.org/2000/svg', 'defs');
      timelineSvg.appendChild(defs);

      const bg = document.createElementNS('http://www.w3.org/2000/svg', 'rect');
      bg.setAttribute('x', '0'); bg.setAttribute('y', '0');
      bg.setAttribute('width', String(W)); bg.setAttribute('height', String(H));
      bg.setAttribute('fill', 'transparent');
      timelineSvg.appendChild(bg);

      const axis = document.createElementNS('http://www.w3.org/2000/svg', 'line');
      axis.setAttribute('x1', String(leftPad));
      axis.setAttribute('y1', '18');
      axis.setAttribute('x2', String(W-rightPad));
      axis.setAttribute('y2', '18');
      axis.setAttribute('stroke', '#8ba0be');
      axis.setAttribute('stroke-width', '1');
      timelineSvg.appendChild(axis);

      const ticks = 6;
      for (let i = 0; i <= ticks; i++) {{
        const c = t0 + Math.floor((span * i) / ticks);
        const x = xOf(c);
        const tl = document.createElementNS('http://www.w3.org/2000/svg', 'line');
        tl.setAttribute('x1', String(x)); tl.setAttribute('x2', String(x));
        tl.setAttribute('y1', '14'); tl.setAttribute('y2', String(H-8));
        tl.setAttribute('stroke', i === 0 || i === ticks ? '#b4c4dd' : '#e0e8f5');
        tl.setAttribute('stroke-width', '1');
        timelineSvg.appendChild(tl);
        const tt = document.createElementNS('http://www.w3.org/2000/svg', 'text');
        tt.setAttribute('x', String(x)); tt.setAttribute('y', '11');
        tt.setAttribute('text-anchor', 'middle');
        tt.setAttribute('font-size', '10');
        tt.setAttribute('fill', '#5f7190');
        tt.textContent = `${{c}}`;
        timelineSvg.appendChild(tt);
      }}

      modules.forEach((m, idx) => {{
        const y = topPad + idx * (rowH + rowGap);
        const rowBg = document.createElementNS('http://www.w3.org/2000/svg', 'rect');
        rowBg.setAttribute('x', String(leftPad));
        rowBg.setAttribute('y', String(y));
        rowBg.setAttribute('width', String(W-leftPad-rightPad));
        rowBg.setAttribute('height', String(rowH));
        rowBg.setAttribute('rx', '4');
        rowBg.setAttribute('ry', '4');
        rowBg.setAttribute('fill', '#f5f8ff');
        rowBg.setAttribute('stroke', '#dbe4f3');
        rowBg.setAttribute('stroke-width', '1');
        timelineSvg.appendChild(rowBg);

        const hwOps = (opsByHwAll[m] || []).filter(o => {{
          const s = Number(o.start_cycle || 0);
          const e = s + Math.max(0, Number(o.duration || 0));
          return e >= t0 && s <= t1;
        }});
        const winUtil = mergedBusyRatio(hwOps, t0, t1);

        const name = document.createElementNS('http://www.w3.org/2000/svg', 'text');
        name.setAttribute('x', String(leftPad - 8));
        name.setAttribute('y', String(y + rowH * 0.5));
        name.setAttribute('text-anchor', 'end');
        name.setAttribute('font-size', '11');
        name.setAttribute('fill', '#334d73');
        name.textContent = `${{m}}  util(win)=${{(winUtil*100).toFixed(1)}}%`;
        timelineSvg.appendChild(name);

        for (const o of hwOps) {{
          const s = Number(o.start_cycle || 0);
          const d = Math.max(0, Number(o.duration || 0));
          const e = s + d;
          const xs = xOf(Math.max(t0, s));
          const xe = xOf(Math.min(t1, e));
          const w = Math.max(1, xe - xs);

          const exec = document.createElementNS('http://www.w3.org/2000/svg', 'rect');
          exec.setAttribute('x', String(xs));
          exec.setAttribute('y', String(y + 7));
          exec.setAttribute('width', String(w));
          exec.setAttribute('height', '12');
          exec.setAttribute('rx', '2');
          exec.setAttribute('ry', '2');
          exec.setAttribute('fill', o.op_id === op.op_id ? '#2d5fa8' : '#4a78b8');
          exec.setAttribute('fill-opacity', o.op_id === op.op_id ? '1.0' : '0.75');
          exec.setAttribute('stroke', o.op_id === op.op_id ? '#173e7a' : 'none');
          const execTitle = document.createElementNS('http://www.w3.org/2000/svg', 'title');
          execTitle.textContent = `${{o.op_id}} execute: start=${{s}}, dur=${{d}}`;
          exec.appendChild(execTitle);
          timelineSvg.appendChild(exec);

          // Approximate memory phase bands from bytes/bindings.
          const rBytes = Number(o.bytes_in || 0);
          const wBytes = Number(o.bytes_out || 0);
          const hasRead = rBytes > 0 && Array.isArray((o.bindings || {{}}).read) && o.bindings.read.length > 0;
          const hasWrite = wBytes > 0 && Array.isArray((o.bindings || {{}}).write) && o.bindings.write.length > 0;
          if (hasRead) {{
            const rEnd = s + Math.max(1, Math.floor(d * 0.2));
            const rx0 = xOf(Math.max(t0, s));
            const rx1 = xOf(Math.min(t1, rEnd));
            const rw = Math.max(1, rx1 - rx0);
            const rb = document.createElementNS('http://www.w3.org/2000/svg', 'rect');
            rb.setAttribute('x', String(rx0));
            rb.setAttribute('y', String(y + 2));
            rb.setAttribute('width', String(rw));
            rb.setAttribute('height', '4');
            rb.setAttribute('fill', '#7fb9ff');
            rb.setAttribute('fill-opacity', '0.9');
            const rt = document.createElementNS('http://www.w3.org/2000/svg', 'title');
            rt.textContent = `${{o.op_id}} read (estimated): bytes=${{rBytes}}`;
            rb.appendChild(rt);
            timelineSvg.appendChild(rb);
          }}
          if (hasWrite) {{
            const wStart = e - Math.max(1, Math.floor(d * 0.2));
            const wx0 = xOf(Math.max(t0, wStart));
            const wx1 = xOf(Math.min(t1, e));
            const ww = Math.max(1, wx1 - wx0);
            const wb = document.createElementNS('http://www.w3.org/2000/svg', 'rect');
            wb.setAttribute('x', String(wx0));
            wb.setAttribute('y', String(y + 20));
            wb.setAttribute('width', String(ww));
            wb.setAttribute('height', '4');
            wb.setAttribute('fill', '#ff8f8f');
            wb.setAttribute('fill-opacity', '0.9');
            const wt = document.createElementNS('http://www.w3.org/2000/svg', 'title');
            wt.textContent = `${{o.op_id}} write (estimated): bytes=${{wBytes}}`;
            wb.appendChild(wt);
            timelineSvg.appendChild(wb);
          }}
        }}
      }});
    }}

    function draw(op) {{
      clearSvg();
      const W = svg.clientWidth || 1000;
      const H = svg.clientHeight || 720;

      const xM = 220, xS = 680, xD = 1140;
      const modules = DATA.modules.map(m => m.id);
      const srams = DATA.sram.map(s => s.id);
      const mems = DATA.hierarchy;

      // Defs: gradients and subtle patterns for texture.
      const defs = add('defs', {{}}, svg);
      const gMod = add('linearGradient', {{id:'gModule', x1:'0%', y1:'0%', x2:'0%', y2:'100%'}}, defs);
      add('stop', {{offset:'0%', 'stop-color':'#f0f7ff'}}, gMod);
      add('stop', {{offset:'100%', 'stop-color':'#d8e9ff'}}, gMod);
      const gModSel = add('linearGradient', {{id:'gModuleSel', x1:'0%', y1:'0%', x2:'0%', y2:'100%'}}, defs);
      add('stop', {{offset:'0%', 'stop-color':'#dff0ff'}}, gModSel);
      add('stop', {{offset:'100%', 'stop-color':'#b9dcff'}}, gModSel);
      const gSram = add('linearGradient', {{id:'gSram', x1:'0%', y1:'0%', x2:'0%', y2:'100%'}}, defs);
      add('stop', {{offset:'0%', 'stop-color':'#fff5df'}}, gSram);
      add('stop', {{offset:'100%', 'stop-color':'#ffe3bb'}}, gSram);
      const gMem = add('linearGradient', {{id:'gMem', x1:'0%', y1:'0%', x2:'0%', y2:'100%'}}, defs);
      add('stop', {{offset:'0%', 'stop-color':'#e8f9ef'}}, gMem);
      add('stop', {{offset:'100%', 'stop-color':'#caefd8'}}, gMem);
      const patSram = add('pattern', {{id:'pSram', width:'8', height:'8', patternUnits:'userSpaceOnUse', patternTransform:'rotate(45)'}}, defs);
      add('line', {{x1:'0', y1:'0', x2:'0', y2:'8', stroke:'#f0c989', 'stroke-width':'1'}}, patSram);
      const shadow = add('filter', {{id:'fShadow', x:'-20%', y:'-20%', width:'140%', height:'140%'}}, defs);
      add('feDropShadow', {{dx:'0', dy:'2', stdDeviation:'2', 'flood-color':'#2a3c5c', 'flood-opacity':'0.20'}}, shadow);

      const yPos = (items) => {{
        if (items.length <= 1) return {{ [items[0] || '']: H/2 }};
        const out = {{}};
        items.forEach((n, i) => out[n] = 60 + i * ((H-120)/(items.length-1)));
        return out;
      }};

      const yM = yPos(modules), yS = yPos(srams), yD = yPos(mems);

      const boundRead = new Set(op.bindings.read || []);
      const boundWrite = new Set(op.bindings.write || []);
      const opDuration = Math.max(1, Number(op.duration || 0));
      const freqMHz = Math.max(1e-9, Number((DATA.edge_stats && DATA.edge_stats.frequency_mhz) || 0));
      const opTimeS = opDuration / (freqMHz * 1e6);
      const dramBwGbps = Math.max(1e-12, Number((DATA.edge_stats && DATA.edge_stats.dram_bandwidth_gbps) || 0));
      const opEdgeMap = {{}};
      (op.edge_stats || []).forEach(es => {{
        opEdgeMap[`${{es.src}}|${{es.dst}}|${{es.mode}}`] = es.bytes || 0;
      }});
      const opMaxEdgeBytes = Math.max(1, ...Object.values(opEdgeMap).map(v => Number(v) || 0));

      // section labels
      add('text', {{x:xM, y:28, class:'label', fill:'#385173'}}, svg).textContent = 'Hardware Modules';
      add('text', {{x:xS, y:28, class:'label', fill:'#6c4e1b'}}, svg).textContent = 'SRAM Blocks';
      add('text', {{x:xD, y:28, class:'label', fill:'#2d6a4f'}}, svg).textContent = 'Memory Hierarchy';

      // module->sram links
      for (const l of DATA.links) {{
        if (!modules.includes(l.src) || !srams.includes(l.dst)) continue;
        let color = '#bbbbbb', width = 1.0, alpha = 0.35;
        const key = `${{l.src}}|${{l.dst}}|${{l.mode}}`;
        const edgeBytes = Number(opEdgeMap[key] || 0);
        const edgeNorm = Math.max(0, edgeBytes / opMaxEdgeBytes);
        if (l.src === op.hw_unit && boundRead.has(l.dst) && l.mode === 'read') {{
          color = '#1f77b4'; width = 1.5 + 5.0 * edgeNorm; alpha = 0.95;
        }}
        if (l.src === op.hw_unit && boundWrite.has(l.dst) && l.mode === 'write') {{
          color = '#d62728'; width = 1.5 + 5.0 * edgeNorm; alpha = 0.95;
        }}
        add(
          'line',
          {{x1:xM+78,y1:yM[l.src],x2:xS-98,y2:yS[l.dst],stroke:color,'stroke-width':width,'stroke-opacity':alpha}},
          svg,
          `edge ${{l.src}} -> ${{l.dst}} (${{l.mode}})\\nbytes=${{Math.round(edgeBytes).toLocaleString()}}`
        );
        if (edgeBytes > 0 && l.src === op.hw_unit && (boundRead.has(l.dst) || boundWrite.has(l.dst))) {{
          const trafficPct = (op.bytes_total > 0) ? (100.0 * edgeBytes / op.bytes_total) : 0.0;
          drawEdgeLabel(xM+78, yM[l.src], xS-98, yS[l.dst], `${{fmtBytes(edgeBytes)}} | ${{trafficPct.toFixed(1)}}%`, l.mode === 'read' ? -8 : 8);
        }}
      }}

      // sram->dram links
      const memNode = mems[mems.length-1];
      const sramToDram = {{}};
      (DATA.edge_stats.sram_to_dram || []).forEach(es => {{
        sramToDram[es.src] = Number(es.bytes || 0);
      }});
      const maxSramToDram = Math.max(1, ...Object.values(sramToDram).map(v => Number(v) || 0));
      for (const s of srams) {{
        const active = boundRead.has(s) || boundWrite.has(s);
        const bytes = Number(sramToDram[s] || 0);
        const norm = Math.max(0, bytes / maxSramToDram);
        add('line', {{
          x1:xS+98,y1:yS[s],x2:xD-78,y2:yD[memNode],
          stroke: active ? '#9467bd' : '#cccccc',
          'stroke-width': active ? (1.2 + 4.0 * norm) : 1.0,
          'stroke-opacity': active ? 0.85 : 0.35
        }}, svg, `edge ${{s}} -> ${{memNode}} (upstream)\\nbytes=${{Math.round(bytes).toLocaleString()}}`);
        if (active && bytes > 0) {{
          const reqGbps = ((bytes / Math.max(1e-12, opTimeS)) * 8.0) / 1e9;
          const utilPct = 100.0 * (reqGbps / dramBwGbps);
          drawEdgeLabel(xS+98, yS[s], xD-78, yD[memNode], `${{fmtBytes(bytes)}} | DRAM ${{utilPct.toFixed(1)}}%`);
        }}
      }}

      // draw module nodes with utilization
      for (const m of modules) {{
        const util = DATA.hw_util[m] || 0;
        const load = DATA.hw_load[m] || 0;
        const selected = (m === op.hw_unit);
        add('rect', {{
          x:xM-78, y:yM[m]-20, width:156, height:40, rx:10, ry:10,
          fill:selected ? 'url(#gModuleSel)' : 'url(#gModule)',
          stroke:selected ? '#1f77b4' : '#789',
          'stroke-width': selected ? 2.0 : 1.0,
          filter:'url(#fShadow)'
        }});
        if (selected) {{
          add('rect', {{x:xM-76, y:yM[m]-18, width:152, height:36, rx:9, ry:9, fill:'none', stroke:'#88c5ff', 'stroke-width':1.1}}, svg);
        }}
        add('text', {{x:xM,y:yM[m]-4,class:'label'}}, svg).textContent = m;
        add('text', {{x:xM,y:yM[m]+11,class:'label',fill:'#444'}}, svg).textContent = `util ${{(util*100).toFixed(1)}}%`;
        add('title', {{}}, svg.lastChild, `busy util=${{(util*100).toFixed(2)}}%, load=${{(load*100).toFixed(2)}}%`);
      }}

      // sram nodes
      for (const s of srams) {{
        const active = boundRead.has(s) || boundWrite.has(s);
        add('rect', {{
          x:xS-98, y:yS[s]-18, width:196, height:36, rx:10, ry:10,
          fill:active ? 'url(#gSram)' : '#f7f7f7',
          stroke:active ? '#cc7a00' : '#aaa',
          'stroke-width': active ? 1.8 : 1.0,
          filter:'url(#fShadow)'
        }});
        if (active) {{
          add('rect', {{
            x:xS-95, y:yS[s]-15, width:190, height:30, rx:8, ry:8,
            fill:'url(#pSram)', 'fill-opacity':0.30, stroke:'none'
          }}, svg);
        }}
        add('text', {{x:xS,y:yS[s],class:'label'}}, svg).textContent = s;
      }}

      // memory hierarchy nodes
      for (const d of mems) {{
        add('rect', {{
          x:xD-78, y:yD[d]-20, width:156, height:40, rx:10, ry:10,
          fill:'url(#gMem)', stroke:'#2e8b57', 'stroke-width':1.2, filter:'url(#fShadow)'
        }});
        add('text', {{x:xD,y:yD[d],class:'label'}}, svg).textContent = d;
      }}

      const extra = {{
        dram_bandwidth_gbps: DATA.edge_stats.dram_bandwidth_gbps,
        op_dram_utilization: op.dram_utilization,
      }};
      details.textContent = JSON.stringify({{...op, extra}}, null, 2);
      drawTimeline(op);
    }}

    const allOps = DATA.ops || [];
    const byId = Object.fromEntries(allOps.map(o => [o.op_id, o]));
    const opsByHwAll = (() => {{
      const map = {{}};
      for (const m of (DATA.modules || [])) map[m.id] = [];
      for (const o of allOps) {{
        if (!map[o.hw_unit]) map[o.hw_unit] = [];
        map[o.hw_unit].push(o);
      }}
      return map;
    }})();
    let viewOps = allOps.slice();
    let currentIndex = 0;
    let selectRenderToken = 0;

    function setPosText() {{
      opPos.textContent = `index ${{currentIndex}} / ${{Math.max(0, viewOps.length-1)}} (view=${{viewOps.length}}, total=${{allOps.length}})`;
    }}

    function populateSelect(targetId) {{
      const myToken = ++selectRenderToken;
      opSelect.innerHTML = '';
      if (!viewOps.length) {{
        details.textContent = 'No operators match current filter.';
        setPosText();
        return;
      }}
      if (targetId) {{
        const idx = viewOps.findIndex(x => x.op_id === targetId);
        currentIndex = idx >= 0 ? idx : 0;
      }} else {{
        currentIndex = Math.max(0, Math.min(currentIndex, viewOps.length - 1));
      }}
      // Draw immediately so UI is responsive even for very large lists.
      draw(viewOps[currentIndex]);
      setPosText();

      // Incremental option rendering avoids blocking the main thread.
      const chunkSize = 300;
      let i = 0;
      const renderChunk = () => {{
        if (myToken !== selectRenderToken) return;
        const frag = document.createDocumentFragment();
        const end = Math.min(viewOps.length, i + chunkSize);
        for (; i < end; i++) {{
          const op = viewOps[i];
          const o = document.createElement('option');
          o.value = op.op_id;
          o.textContent = `${{op.op_id}} | ${{op.op_type}} | hw=${{op.hw_unit}} | dur=${{op.duration}}`;
          frag.appendChild(o);
        }}
        opSelect.appendChild(frag);
        if (i < viewOps.length) {{
          setTimeout(renderChunk, 0);
        }} else {{
          if (myToken !== selectRenderToken) return;
          if (opSelect.options.length > currentIndex) {{
            opSelect.selectedIndex = currentIndex;
          }}
          setPosText();
        }}
      }};
      renderChunk();
    }}

    function gotoIndex(nextIdx) {{
      if (!viewOps.length) return;
      currentIndex = Math.max(0, Math.min(viewOps.length - 1, nextIdx));
      if (opSelect.options.length > currentIndex) {{
        opSelect.selectedIndex = currentIndex;
      }}
      draw(viewOps[currentIndex]);
      setPosText();
    }}

    function applyFilter() {{
      const q = String(opFilter.value || '').trim().toLowerCase();
      if (!q) {{
        viewOps = allOps.slice();
      }} else {{
        viewOps = allOps.filter(op =>
          String(op.op_id).toLowerCase().includes(q) ||
          String(op.op_type).toLowerCase().includes(q) ||
          String(op.hw_unit).toLowerCase().includes(q)
        );
      }}
      populateSelect();
    }}

    opSelect.addEventListener('change', () => {{
      currentIndex = Math.max(0, opSelect.selectedIndex);
      if (viewOps[currentIndex]) draw(viewOps[currentIndex]);
      setPosText();
    }});

    filterBtn.addEventListener('click', applyFilter);
    clearFilterBtn.addEventListener('click', () => {{
      opFilter.value = '';
      applyFilter();
    }});
    opFilter.addEventListener('keydown', (e) => {{ if (e.key === 'Enter') applyFilter(); }});

    jumpBtn.addEventListener('click', () => {{
      const idx = Number(jumpIndex.value);
      if (Number.isFinite(idx)) gotoIndex(idx);
    }});
    jumpOpBtn.addEventListener('click', () => {{
      const id = String(jumpOpId.value || '').trim();
      if (!id) return;
      const idx = viewOps.findIndex(x => x.op_id === id);
      if (idx >= 0) {{
        gotoIndex(idx);
        return;
      }}
      // Fallback: jump globally then focus within filtered list if possible.
      const globalOp = byId[id];
      if (globalOp) {{
        if (viewOps !== allOps) {{
          viewOps = allOps.slice();
          opFilter.value = '';
          populateSelect(id);
        }} else {{
          populateSelect(id);
        }}
      }}
    }});

    const bindStep = (id, step) => {{
      const el = document.getElementById(id);
      el.addEventListener('click', () => gotoIndex(currentIndex + step));
    }};
    firstBtn.addEventListener('click', () => gotoIndex(0));
    lastBtn.addEventListener('click', () => gotoIndex(viewOps.length - 1));
    bindStep('prev1000', -1000);
    bindStep('prev100', -100);
    bindStep('prev10', -10);
    bindStep('prev1', -1);
    bindStep('next1', 1);
    bindStep('next10', 10);
    bindStep('next100', 100);
    bindStep('next1000', 1000);

    document.addEventListener('keydown', (e) => {{
      if (!viewOps.length) return;
      if (e.key === 'j' || e.key === 'ArrowDown') {{ gotoIndex(currentIndex + 1); }}
      else if (e.key === 'k' || e.key === 'ArrowUp') {{ gotoIndex(currentIndex - 1); }}
      else if (e.key === 'PageDown') {{ gotoIndex(currentIndex + 100); }}
      else if (e.key === 'PageUp') {{ gotoIndex(currentIndex - 100); }}
      else if (e.key === 'Home') {{ gotoIndex(0); }}
      else if (e.key === 'End') {{ gotoIndex(viewOps.length - 1); }}
    }});

    if (allOps.length > 0) populateSelect();
    else details.textContent = 'No operators available.';
    }}

    fetch(DATA_URL, {{ cache: 'no-store' }})
      .then((resp) => {{
        if (!resp.ok) throw new Error('Failed to load topology data: HTTP ' + resp.status);
        return resp.json();
      }})
      .then(boot)
      .catch((err) => {{
        const pre = document.getElementById('details');
        if (pre) pre.textContent = 'Failed to load topology data from ' + DATA_URL + '\\n' + String(err);
      }});
  </script>
</body>
</html>
"""
        out_path.write_text(html, encoding="utf-8")
        print(f"Topology viewer generated: {out_path}")
        return 0
    except Exception as e:
        print(f"Topology generation failed: {e}")
        if verbose:
            import traceback
            traceback.print_exc()
        return 1

