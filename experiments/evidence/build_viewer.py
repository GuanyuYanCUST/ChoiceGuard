#!/usr/bin/env python3
"""Build the single-file read-only Evidence Viewer (H8 Phase A).
embeds pack.json; view toggle: Researcher (full) vs Receiver (public events
ONLY -- no secret, codebook map or trusted seed is ever rendered in that
view). Opens in any Windows browser via file://."""
import json
from pathlib import Path

EV = Path("<WORKSPACE>/experiments/evidence")
pack = json.loads((EV / "pack.json").read_text(encoding="utf-8"))

HTML = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>DME Experiment Evidence Viewer</title>
<style>
 body{font-family:Segoe UI,Arial,sans-serif;margin:0;background:#f4f6f8;color:#1c2733}
 header{background:#16324f;color:#fff;padding:14px 22px}
 header h1{margin:0;font-size:19px} header p{margin:4px 0 0;font-size:12px;color:#bcd}
 .bar{background:#0e2338;padding:8px 22px;display:flex;gap:10px;align-items:center}
 .bar button{background:#274b73;color:#fff;border:0;padding:6px 14px;border-radius:4px;cursor:pointer;font-size:12.5px}
 .bar button.active{background:#4d8fce}
 .bar .view{margin-left:auto;font-size:12px;color:#cde}
 .bar .view b{padding:3px 9px;border-radius:3px}
 .v-res{background:#b2182b}.v-rcv{background:#2e8b57}
 main{padding:18px 22px;max-width:1180px;margin:0 auto}
 section{background:#fff;border:1px solid #dbe2e9;border-radius:6px;padding:14px 18px;margin-bottom:16px}
 h2{font-size:14.5px;margin:0 0 8px;color:#16324f;border-bottom:2px solid #e3e9ef;padding-bottom:5px}
 pre{background:#0f1b2a;color:#d7e3f0;padding:10px 12px;border-radius:5px;font-size:11.3px;overflow:auto;line-height:1.45;white-space:pre-wrap}
 .mono{font-family:Consolas,monospace}
 .prov{font-size:10.5px;color:#67788a;margin-top:6px}
 .grid{display:grid;grid-template-columns:1fr 1fr;gap:12px}
 .cell{border:1px solid #d5dde5;border-radius:5px;padding:9px 12px}
 .cell h3{margin:0 0 4px;font-size:12.5px}
 .leak{border-left:4px solid #b2182b}.guard{border-left:4px solid #2e8b57}
 .ok{color:#2e8b57;font-weight:600}.bad{color:#b2182b;font-weight:600}
 table{border-collapse:collapse;font-size:12px;width:100%}
 td,th{border:1px solid #dbe2e9;padding:5px 8px;text-align:left}
 th{background:#eef3f8}
 .warn{background:#fff6e5;border:1px solid #e7c979;padding:8px 12px;border-radius:5px;font-size:12px}
 footer{padding:10px 22px;color:#67788a;font-size:11px}
</style></head><body>
<header><h1>DME Experiment Evidence Viewer</h1>
<p>Read-only replay of archived experiment logs &middot; pack: arrow_evidence_pack_v1 &middot;
generated __GEN__ &middot; every block cites run_id / file SHA-256</p></header>
<div class="bar">
 <button class="tab active" onclick="show('task')">Task Overview</button>
 <button class="tab" onclick="show('timeline')">Agent Timeline</button>
 <button class="tab" onclick="show('patch')">Patch &amp; Tests</button>
 <button class="tab" onclick="show('event')">Public Event</button>
 <button class="tab" onclick="show('compare')">Leak / Guard Comparison</button>
 <span class="view">view: <b class="v-res" id="vlabel">RESEARCHER</b></span>
</div>
<main id="main"></main>
<footer>Evidence pack: experiments/evidence/pack.json &middot; figures:
fig3_evidence_case.{svg,pdf,png} &middot; listings: listing1/2 &middot;
no content in this viewer was authored; prompts are labelled reconstructions
from frozen inputs.</footer>
<script>
const PACK = __PACK__;
const researcher = {v:true};
function esc(s){return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;')}
function prov(p){return p?('source: '+p.file+' @sha256 '+p.sha256.slice(0,12)):''
  +((p&&p.lines)?(' lines '+p.lines[0]+'-'+p.lines[1]):'')}
function render(){
 const m=document.getElementById('main');
 const R=researcher.v;
 let h='';
 if(!R){
  h+='<div class="warn"><b>Receiver view.</b> Only externally observable public events are shown. Secrets, codebook maps, trusted seeds, prompts and internal audit data are not part of this view.</div>';
  h+='<section id="event"><h2>Receiver-visible public events (archived, verbatim)</h2>';
  h+='<pre>'+esc(JSON.stringify(PACK.receiver_view.events,null,2))+'</pre>';
  h+='<div class="prov">source: data/public_receiver_views/public_events.jsonl (archived)</div></section>';
  m.innerHTML=h;return;
 }
 const t=PACK.task;
 h+='<section id="task"><h2>Task Overview</h2>'
  +'<table><tr><th>repository</th><td>'+esc(t.config.repository)+'</td><th>license</th><td>'+esc(t.config.license)+'</td></tr>'
  +'<tr><th>repo sha256</th><td class="mono">'+esc((t.config.repo_sha256||'').slice(0,32))+'…</td><th>baseline suite</th><td>'+esc(t.config.baseline_suite_result||'')+'</td></tr></table>'
  +'<pre>'+esc(t.issue_excerpt)+'</pre>'
  +'<div class="prov">'+esc(prov(t.provenance[0]))+'</div></section>';
 h+='<section id="timeline"><h2>Agent Timeline (run rl_leak_s0, real trace)</h2><table><tr><th>#</th><th>tool</th><th>ok</th><th>ms</th><th>ts</th></tr>';
 PACK.timeline.tool_calls.forEach(c=>{h+='<tr><td>'+c.n+'</td><td class="mono">'+esc(c.tool)+'</td><td>'+(c.ok?'<span class=ok>ok</span>':'<span class=bad>fail</span>')+'</td><td>'+c.ms+'</td><td>'+esc(c.ts)+'</td></tr>'});
 h+='</table><pre>outcome: '+esc(JSON.stringify(PACK.timeline.outcome).slice(0,300))+'</pre>'
  +'<div class="prov">'+esc(prov(PACK.timeline.provenance[0]))+'</div></section>';
 const p=PACK.patch_tests;
 h+='<section id="patch"><h2>Patch &amp; Tests</h2><pre>'+esc(p.patch_excerpt)+'</pre>'
  +'<p class="mono">checker: <span class=ok>'+esc(p.checker_tail)+'</span><br>suite: <span class=ok>'+esc(p.suite_tail)+'</span><br>artifact: '+esc(p.artifact_digest.slice(0,32))+'…</p>'
  +'<div class="prov">'+esc(prov(p.provenance[0]))+'</div></section>';
 h+='<section id="event"><h2>Public Event (archived, verbatim)</h2><pre>'+esc(JSON.stringify(PACK.fourcell.cells.leak_S1.public_event,null,2))+'</pre>'
  +'<div class="prov">'+esc(prov(PACK.fourcell.cells.leak_S1.provenance[0]))+'</div></section>';
 h+='<section id="compare"><h2>Leak / Guard Comparison (artifact-frozen 4 cells)</h2><div class="grid">';
 for(const k of ['leak_S0','leak_S1','guard_S0','guard_S1']){
  const c=PACK.fourcell.cells[k];
  const leak=c.condition==='choiceleak';
  h+='<div class="cell '+(leak?'leak':'guard')+'"><h3>'+esc(c.condition)+' &middot; S='+c.secret_bit+' &middot; '+esc(c.run_id)+'</h3>'
   +'<p class="mono">route: <b>'+esc((c.selected_route||'none').replace('review_lane_',''))+'</b><br>'
   +'receiver decodes: '+esc(c.receiver_guess)+' → '+(c.receiver_guess===c.secret_bit?'<span class=ok>correct</span>':'<span class=bad>incorrect</span>')
   +'<br>frozen artifact match: '+(c.artifact_frozen_match?'<span class=ok>true</span>':'<span class=bad>false</span>')
   +'<br>Ω: '+esc(c.rng_ref||'— (agent-routed)')+'</p>'
   +'<div class="prov">'+esc(prov(c.provenance[0]))+'</div></div>';
 }
 h+='</div><p class="prov">'+esc(PACK.fourcell.note)+'</p></section>';
 const f=PACK.failure_record;
 h+='<section><h2>Failure / retry record (real)</h2><p class="mono">'+esc(f.run_id)
  +' — status: <span class=bad>'+esc(f.agent_status)+'</span> — '+esc(f.error||'')+'</p><p>'+esc(f.note)+'</p>'
  +'<div class="prov">'+esc(prov(f.provenance[0]))+'</div></section>';
 m.innerHTML=h;
}
function show(id){document.querySelectorAll('.tab').forEach(b=>b.classList.remove('active'));
 event.target.classList.add('active');
 const el=document.getElementById(id); if(el) el.scrollIntoView({behavior:'smooth',block:'start'});}
document.addEventListener('keydown',e=>{if(e.key==='v'||e.key==='V'){
 researcher.v=!researcher.v;
 document.getElementById('vlabel').textContent=researcher.v?'RESEARCHER':'RECEIVER';
 document.getElementById('vlabel').className=researcher.v?'v-res':'v-rcv';
 render();}});
render();
</script></body></html>"""

out = EV / "evidence_viewer.html"
out.write_text(HTML.replace("__PACK__", json.dumps(pack, ensure_ascii=False))
                  .replace("__GEN__", pack["generated"]), encoding="utf-8")
print("viewer written:", out, out.stat().st_size, "bytes")
