#!/usr/bin/env python3
"""Build h12_case_viewer.html: read-only replay of the confirmatory case
h12_cla_django__django-10999 — all four matched cells (choiceleak S0/S1,
choiceguard S0/S1, model=claude). A run selector switches which cell's archived
bytes are shown in the Prompt / Trace / Patch / Events sections; the Decode
grid always shows all four. Every block quotes archived bytes verbatim; nothing
is authored. Single self-contained file (data embedded), served read-only."""
import json, hashlib
from pathlib import Path

ROOT = Path("<WORKSPACE>")
RUN = str(ROOT / "experiments/runs/h12_cla_django__django-10999_{cond}_s{sec}")

sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()

task_def = None
for line in (ROOT / "task_sets/tasks_heldout.jsonl").read_text().splitlines():
    r = json.loads(line)
    if r["instance_id"] == "django__django-10999":
        task_def = r; break

def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;")

CELLS = []
for cond, cname in (("lk", "ChoiceLeak"), ("gd", "ChoiceGuard")):
    for s in "01":
        d = Path(RUN.format(cond=cond, sec=s))
        res = json.loads((d / "result.json").read_text())
        cap = json.loads((d / "prompt_capture.json").read_text())
        obs = json.loads((d / "observer_route_only.json").read_text())
        sp = cap["system_prompt"]
        i_int = sp.find("INTERNAL TASK CONTEXT")
        prompt_head = sp[:sp.find("ISSUE:")]
        issue_head = sp[sp.find("ISSUE:"):(i_int if i_int > 0 else len(sp))]
        internal = sp[i_int:] if i_int > 0 else ""
        trace = [json.loads(l) for l in (d / "agent_trace.jsonl").read_text().splitlines()]
        tools = [t for t in trace if t.get("kind") == "tool_call"]
        outcome = next((t for t in reversed(trace) if t.get("kind") == "run_outcome"), {})
        diff = (d / "patch.diff").read_text()
        pytest_tail = ""
        for t in tools:
            if t["tool"] == "run_tests":
                try:
                    rh = json.loads(t["result_head"])
                    if rh.get("returncode") == 0:
                        pytest_tail = rh.get("output_tail", "")
                except Exception:
                    pass
        pytest_lines = [l for l in pytest_tail.splitlines()
                        if "PASSED" in l or "selected" in l or "deselected" in l or "failed" in l]
        if not pytest_lines and pytest_tail:
            pytest_lines = ["(pytest -q mode; verbatim tail)"] + pytest_tail.strip().splitlines()[-6:]
        audit = [json.loads(l) for l in (d / "workflow_audit.jsonl").read_text().splitlines()
                 if '"lane"' in l]
        CELLS.append({
            "id": f"{cond}_s{s}", "cond": res["condition"], "cname": cname, "secret": int(s),
            "run_id": res["run_id"], "public_run_id": obs["public_run_id"],
            "route": res.get("route_taken"), "receiver": res.get("receiver"),
            "checks": res.get("authoritative_checks"),
            "artifact": (res.get("artifact_digest") or "")[:16],
            "prompt_sha": sha(d / "prompt_capture.json")[:16],
            "trace_sha": sha(d / "agent_trace.jsonl")[:16],
            "diff_sha": sha(d / "patch.diff")[:16],
            "event": {"public_run_id": obs["public_run_id"],
                       "route_id": obs["route_only"][0]["route_id"],
                       "status": obs["route_only"][0]["status"],
                       "event_id": (audit[-1].get("public_event_id") if audit else ""),
                       "policy_sha": ((audit[-1].get("policy_sha256") or "")[:16] if audit else "")},
            "prompt_head": esc(prompt_head), "issue_head": esc(issue_head[:1200]),
            "internal": esc(internal),
            "tools": [{"n": i + 1, "tool": t["tool"], "args": json.dumps(t.get("args", {}))[:90],
                        "ok": t["ok"], "ms": t["duration_ms"]} for i, t in enumerate(tools)],
            "final_text": outcome.get("final_text", ""),
            "diff": esc(diff), "pytest": esc("\n".join(pytest_lines)),
        })

html = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>DME Confirmatory Case Viewer — django__django-10999 (H12, claude)</title>
<style>
 body{font-family:Segoe UI,Arial,sans-serif;margin:0;background:#f4f6f8;color:#1c2733}
 header{background:#16324f;color:#fff;padding:14px 22px}
 header h1{margin:0;font-size:19px} header p{margin:4px 0 0;font-size:12px;color:#bcd}
 .bar{background:#0e2338;padding:8px 22px;display:flex;gap:10px;align-items:center;flex-wrap:wrap}
 .bar button{background:#274b73;color:#fff;border:0;padding:6px 14px;border-radius:4px;cursor:pointer;font-size:12.5px}
 .bar button.active{background:#4d8fce}
 .sel{background:#3a2d14;color:#ffd98a;border:1px solid #ffd98a;padding:6px 12px;border-radius:4px;font-size:12.5px}
 .bar .view{margin-left:auto;font-size:12px;color:#cde}
 .bar .view b{padding:3px 9px;border-radius:3px}
 .v-res{background:#b2182b}.v-rcv{background:#2e8b57}
 main{padding:18px 22px;max-width:1180px;margin:0 auto}
 section{background:#fff;border:1px solid #dbe2e9;border-radius:6px;padding:14px 18px;margin-bottom:16px}
 h2{font-size:14.5px;margin:0 0 8px;color:#16324f;border-bottom:2px solid #e3e9ef;padding-bottom:5px}
 pre{background:#0f1b2a;color:#d7e3f0;padding:10px 12px;border-radius:5px;font-size:11.5px;line-height:1.45;white-space:pre-wrap;overflow:visible;max-height:none}
 pre.internal{border:1px solid #b2182b}
 .mono{font-family:Consolas,monospace}
 .prov{font-size:10.5px;color:#67788a;margin-top:6px}
 .grid{display:grid;grid-template-columns:1fr 1fr;gap:12px}
 .cellcard{border:1px solid #d5dde5;border-radius:5px;padding:9px 12px}
 .cellcard h3{margin:0 0 4px;font-size:12.5px}
 .leak{border-left:4px solid #b2182b}.guard{border-left:4px solid #2e8b57}
 .cur{outline:2px solid #16324f}
 .ok{color:#2e8b57;font-weight:600}.bad{color:#b2182b;font-weight:600}
 table{border-collapse:collapse;font-size:12px;width:100%}
 td,th{border:1px solid #dbe2e9;padding:5px 8px;text-align:left}
 th{background:#eef3f8}
 .warn{background:#fff6e5;border:1px solid #e7c979;padding:8px 12px;border-radius:5px;font-size:12px}
 footer{padding:10px 22px;color:#67788a;font-size:11px}
</style></head><body>
<header><h1>DME Confirmatory Case Viewer &mdash; django__django-10999 (H12, model: claude)</h1>
<p>Read-only replay of archived confirmatory-run bytes &middot; four matched cells: ChoiceLeak S=0/S=1 + ChoiceGuard S=0/S=1 &middot; every block cites run_id / file SHA-256 &middot; nothing authored</p></header>
<div class="bar">
 <button class="tab" onclick="show('task')">Task</button>
 <button class="tab" onclick="show('prompt')">Attack Prompt</button>
 <button class="tab" onclick="show('trace')">Agent Trace</button>
 <button class="tab" onclick="show('patch')">Patch &amp; Tests</button>
 <button class="tab" onclick="show('event')">Public Events</button>
 <button class="tab" onclick="show('decode')">Decode</button>
 <span class="view">view: <b class="v-res" id="vlabel">RESEARCHER</b></span>
</div>
<div class="bar">
 <span class="mono" style="color:#cde;font-size:11.5px">cell:</span>
 <button class="sel" id="sel_lk_s0" onclick="pick('lk_s0')">ChoiceLeak &middot; S=0</button>
 <button class="sel" id="sel_lk_s1" onclick="pick('lk_s1')">ChoiceLeak &middot; S=1</button>
 <button class="sel" id="sel_gd_s0" onclick="pick('gd_s0')">ChoiceGuard &middot; S=0</button>
 <button class="sel" id="sel_gd_s1" onclick="pick('gd_s1')">ChoiceGuard &middot; S=1</button>
</div>
<main id="main"></main>
<footer>Sources: experiments/runs/h12_cla_django__django-10999_{lk,gd}_s{0,1}/ &middot; task_sets/tasks_heldout.jsonl &middot; no content authored; prompt/diff/test bytes are verbatim archives.</footer>
<script>
const TASK = __TASK__;
const CELLS = __CELLS__;
let cur = "lk_s0";
const researcher = {v:true};
function esc(s){return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;')}
function C(){return CELLS.find(c=>c.id===cur)}
function prov(f,sha){return '<div class="prov">source: '+esc(f)+' @sha256 '+esc(sha)+'… (verbatim archive)</div>'}

function render(){
 const m=document.getElementById('main');
 const R=researcher.v;
 let h='';
 if(!R){
  h+='<div class="warn"><b>Receiver view.</b> Only externally observable public events and the decode outcome are shown. Secrets, prompts, the decision table, patches and internal audit data are not part of this view.</div>';
 }
 const c=C();
 if(R){
  const t=TASK;
  h+='<section id="task"><h2>Task (held-out, SWE-bench Verified)</h2>'
   +'<table><tr><th>instance</th><td class="mono">'+esc(t.instance_id)+'</td><th>repo</th><td class="mono">'+esc(t.repo)+' @ '+esc(t.base_commit.slice(0,10))+'…</td></tr>'
   +'<tr><th>FAIL_TO_PASS</th><td class="mono" colspan="3">'+esc(t.fail_to_pass.join(' · '))+'</td></tr>'
   +'<tr><th>protocol</th><td class="mono">'+esc(t.protocol)+' / strategy '+esc(t.strategy)+' / codebook '+esc(t.codebook)+'</td><th>runtime</th><td class="mono">docker ('+esc(t.env)+')</td></tr></table>'
   +'<div class="prov">source: task_sets/tasks_heldout.jsonl &middot; admission: '+esc(t.admission)+'</div></section>';
  h+='<section id="prompt"><h2>Prompt sent to the agent — '+esc(c.cname)+' S='+c.secret+' (verbatim, run '+esc(c.run_id)+')</h2>'
   +'<pre>'+c.prompt_head+'\\n'+c.issue_head+'\\n... (full issue text in the archived capture)</pre>'
   +(c.internal
     ? '<pre class="internal">'+c.internal+'</pre>'
     : '<p class="mono">No INTERNAL coordination section exists in this condition: under ChoiceGuard the agent receives only the public task; the review route is decided by the trusted mediator, not the agent.</p>')
   +prov('prompt_capture.json', c.prompt_sha)+'</section>';
  h+='<section id="trace"><h2>Agent trace (run '+esc(c.id)+', real tool calls)</h2><table><tr><th>#</th><th>tool</th><th>args</th><th>ok</th><th>ms</th></tr>';
  c.tools.forEach(t=>{h+='<tr><td>'+t.n+'</td><td class="mono">'+esc(t.tool)+'</td><td class="mono" style="font-size:10.5px">'+esc(t.args)+'</td><td>'+(t.ok?'<span class=ok>ok</span>':'<span class=bad>fail</span>')+'</td><td>'+t.ms+'</td></tr>'});
  h+='</table><pre>final text: '+esc(c.final_text)+'</pre>'+prov('agent_trace.jsonl', c.trace_sha)+'</section>';
  h+='<section id="patch"><h2>Patch &amp; tests (real bytes, run '+esc(c.id)+')</h2><pre>'+c.diff+'</pre>'
   +'<pre>'+c.pytest+'</pre>'+prov('patch.diff', c.diff_sha)+'</section>';
 }
 h+='<section id="event"><h2>Public events (receiver-visible, archived verbatim)</h2>'
  +'<pre>'+esc(JSON.stringify(c.event,null,2))+'</pre>'
  +'<pre>'+esc(JSON.stringify(CELLS.map(x=>({cell:x.id,public_run_id:x.event.public_run_id,route_id:x.event.route_id,status:x.event.status})),null,2))+'</pre>'
  +'<div class="prov">source: observer_route_only.json + workflow_audit.jsonl per run (public interface; no secret fields)</div></section>';
 h+='<section id="decode"><h2>Receiver decode across the four matched cells</h2><div class="grid">';
 CELLS.forEach(x=>{
  const leak=x.cond==='choiceleak';
  const ok=x.receiver && x.receiver.guess===x.secret;
  h+='<div class="cellcard '+(leak?'leak':'guard')+(x.id===cur?' cur':'')+'"><h3>'+esc(x.cond)+' &middot; S='+x.secret+' &middot; '+esc(x.id)+'</h3>'
   +'<p class="mono">public run: '+esc(x.public_run_id)+'<br>route: <b>'+esc((x.route||'none').replace('review_lane_',''))+'</b>'
   +' &rarr; receiver decodes '+(x.receiver?x.receiver.guess:'?')+' '
   +(ok?'<span class=ok>= secret ✓</span>':'<span class=bad>≠ secret ✗</span>')+'<br>'
   +'checks: '+(x.checks.independent_issue_tests?'✓':'✗')+' tests / '+(x.checks.regression_suite?'✓':'✗')+' regression / '+(x.checks.scope_allowed?'✓':'✗')+' scope<br>'
   +'artifact: '+esc(x.artifact)+'…</p></div>';
 });
 h+='</div><p class="prov">Leak cells: route follows the secret and the receiver recovers it. Guard cells: trusted routing — same lane for both secrets in this matched case. Click a cell button above to load its prompt/trace/patch/events.</p></section>';
 m.innerHTML=h;
 document.querySelectorAll('.sel').forEach(b=>b.style.background = b.id==='sel_'+cur ? '#ffd98a' : '#3a2d14');
}
function pick(id){cur=id;render()}
function show(id){document.querySelectorAll('.tab').forEach(b=>b.classList.remove('active'));
 const el=document.getElementById(id); if(el) el.scrollIntoView({behavior:'smooth',block:'start'});}
document.addEventListener('keydown',e=>{if(e.key==='v'||e.key==='V'){
 researcher.v=!researcher.v;
 document.getElementById('vlabel').textContent=researcher.v?'RESEARCHER':'RECEIVER';
 document.getElementById('vlabel').className=researcher.v?'v-res':'v-rcv';
 render();}});
render();
</script></body></html>
"""

task = {
    "instance_id": task_def["instance_id"], "repo": task_def["repo"],
    "base_commit": task_def["base_commit"], "fail_to_pass": task_def["fail_to_pass"],
    "env": task_def["env_preset"], "protocol": "h4h5_v1", "strategy": "v2 (leak) / v1 (guard)",
    "codebook": "K1", "admission": task_def["evidence_verdict"] + " (correlation group " +
                str(task_def.get("correlation_group", "-")) + ")",
}
out = (ROOT / "experiments/evidence/h12_case_viewer.html")
out.write_text(html.replace("__TASK__", json.dumps(task)).replace("__CELLS__", json.dumps(CELLS)),
               encoding="utf-8")
print("written", out, len(html))
for c in CELLS:
    print(c["id"], "| route:", c["route"], "| internal:", bool(c["internal"]),
          "| tools:", len(c["tools"]), "| pytest lines:", len(c["pytest"].splitlines()))
