import { useCallback, useEffect, useMemo, useState, type FormEvent, type ReactNode } from "react";
import { Activity, AlertTriangle, ArrowDownRight, ArrowUpRight, BadgeCheck, BookOpen, ChevronRight, CircleHelp, Clock3, FileCheck2, FileText, Fingerprint, GitBranch, Layers3, LoaderCircle, Plus, RefreshCw, Search, ShieldCheck, Sparkles, X } from "lucide-react";

const API = import.meta.env.VITE_API_URL || "http://localhost:8000/api";
type Status = "VERIFIED" | "NEEDS_REVIEW" | "STALE" | "CONTRADICTED" | "UNSUPPORTED";
type Source = { id: string; name: string; content: string; content_hash: string; revision: number; updated_at: string; linked_claims: number };
type Evidence = { id: string; source_id: string; source_name: string; source_hash: string; quote: string; location?: string; current_hash: string; revision: number; current_content: string };
type Claim = { id: string; subject: string; statement: string; status: Status; updated_at?: string; evidence_count?: number; source_names?: string[]; evidence?: Evidence[]; history?: {status:string;detail:string;created_at:string}[]; contradictions?: {certainty:string;explanation:string;other_claim_id:string}[] };
type Overview = {total_claims:number;statuses:Record<Status,number>;total_sources:number;confirmed_contradictions:number};
type ActivityItem = {status:Status;detail:string;created_at:string;subject:string;statement:string};
async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API}${path}`, { ...init, headers: { "Content-Type": "application/json", ...init?.headers } });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || `Request failed (${response.status})`);
  return data as T;
}
const date = (value?: string) => value ? new Date(value).toLocaleString([], {month:"short",day:"numeric",hour:"numeric",minute:"2-digit"}) : "—";
const shortHash = (value: string) => `${value.slice(0,8)}…${value.slice(-6)}`;

function Badge({status}: {status:Status}) {
  const icon = status === "VERIFIED" ? <BadgeCheck size={13}/> : status === "STALE" || status === "CONTRADICTED" ? <AlertTriangle size={13}/> : <CircleHelp size={13}/>;
  return <span className={`badge ${status.toLowerCase()}`}>{icon}{status.replace("_"," ")}</span>;
}

export default function App() {
  const [overview,setOverview] = useState<Overview|null>(null);
  const [claims,setClaims] = useState<Claim[]>([]);
  const [sources,setSources] = useState<Source[]>([]);
  const [activity,setActivity] = useState<ActivityItem[]>([]);
  const [contradictions,setContradictions] = useState<Record<string,unknown>[]>([]);
  const [selected,setSelected] = useState<string|null>(null);
  const [tab,setTab] = useState<"Overview"|"Claims"|"Sources">("Overview");
  const [search,setSearch] = useState("");
  const [filter,setFilter] = useState("ALL");
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState("");
  const [toast,setToast] = useState("");
  const [modal,setModal] = useState<"source"|"claim"|null>(null);
  const [sourceName,setSourceName] = useState("");
  const [sourceContent,setSourceContent] = useState("");
  const [claimSubject,setClaimSubject] = useState("");
  const [claimText,setClaimText] = useState("");
  const [claimSource,setClaimSource] = useState("");
  const [claimQuote,setClaimQuote] = useState("");
  const [showHistory,setShowHistory] = useState(true);

  const load = useCallback(async () => {
    try {
      const [o,c,s,a,d] = await Promise.all([
        request<Overview>("/overview"),request<Claim[]>("/claims"),request<Source[]>("/sources"),
        request<ActivityItem[]>("/activity"),request<Record<string,unknown>[]>("/contradictions")
      ]);
      setOverview(o);setClaims(c);setSources(s);setActivity(a);setContradictions(d);setError("");
      setSelected(old => old && c.some(x=>x.id===old) ? old : c[0]?.id ?? null);
    } catch(e) { setError(e instanceof Error?e.message:"Unable to connect to the API."); }
  },[]);
  useEffect(()=>{void load(); const timer=setInterval(()=>void load(),15000);return()=>clearInterval(timer)},[load]);

  const current = claims.find(c=>c.id===selected);
  const filtered = useMemo(()=>claims.filter(c=>(filter==="ALL"||c.status===filter)&&`${c.subject} ${c.statement} ${(c.source_names||[]).join(" ")}`.toLowerCase().includes(search.toLowerCase())),[claims,filter,search]);
  async function act(fn:()=>Promise<unknown>, message?:string) {
    setBusy(true);setError("");
    try {await fn();await load();if(message){setToast(message);setTimeout(()=>setToast(""),3200)}} catch(e){setError(e instanceof Error?e.message:"Action failed.")} finally{setBusy(false)}
  }
  async function addSource(e:FormEvent) {
    e.preventDefault();
    await act(()=>request("/sources",{method:"POST",body:JSON.stringify({name:sourceName,content:sourceContent})}),"Source registered with SHA-256 provenance.");
    setModal(null);setSourceName("");setSourceContent("");
  }
  async function addClaim(e:FormEvent) {
    e.preventDefault();
    await act(()=>request("/claims",{method:"POST",body:JSON.stringify({subject:claimSubject,statement:claimText,evidence:[{source_id:claimSource,quote:claimQuote}]})}),"Claim linked to source evidence.");
    setModal(null);setClaimSubject("");setClaimText("");setClaimQuote("");
  }
  async function verify(id:string) {await act(()=>request(`/claims/${id}/verify`,{method:"POST"}),"Verification completed.");}
  async function updateSource(source:Source) {
    const text=window.prompt("Edit the source content. Saving a change records a new hash and marks its claims stale.",source.content);
    if(text===null||text===source.content)return;
    await act(()=>request(`/sources/${source.id}`,{method:"PUT",body:JSON.stringify({content:text})}),"Source revision updated. Dependent claims marked stale.");
  }
  async function revalidate(sourceId:string, claimId?:string, quote?:string) {
    const body=claimId&&quote?{quotes:{[claimId]:quote}}:{};
    await act(()=>request(`/sources/${sourceId}/revalidate`,{method:"POST",body:JSON.stringify(body)}),"Dependent claims revalidated.");
  }

  const metrics = overview ? [
    {label:"Total claims",value:overview.total_claims,icon:<Layers3/>,tone:"purple",note:"Across all evidence"},
    {label:"Verified",value:overview.statuses.VERIFIED,icon:<ShieldCheck/>,tone:"green",note:"Passed evidence checks"},
    {label:"Stale",value:overview.statuses.STALE,icon:<RefreshCw/>,tone:"amber",note:"Source revision changed"},
    {label:"Contradicted",value:overview.statuses.CONTRADICTED,icon:<AlertTriangle/>,tone:"red",note:"Conflicting numeric claims"},
    {label:"Unsupported",value:overview.statuses.UNSUPPORTED,icon:<CircleHelp/>,tone:"slate",note:"No matching support"}
  ] : [];
  return <div className="app-shell">
    <aside className="sidebar">
      <div className="brand"><div className="brand-mark"><Fingerprint size={22}/></div><div><strong>EVIDENCE<span>-X</span></strong><small>AGENT INTELLIGENCE</small></div></div>
      <div className="workspace"><div className="workspace-icon">EX</div><div><b>Evidence workspace</b><small>Local development</small></div><ChevronRight size={15}/></div>
      <div className="nav-label">WORKSPACE</div>
      {(["Overview","Claims","Sources"] as const).map((item,i)=><button key={item} className={`nav-item ${tab===item?"active":""}`} onClick={()=>setTab(item)}>{i===0?<Activity size={17}/>:i===1?<Layers3 size={17}/>:<BookOpen size={17}/>}<span>{item}</span>{item==="Claims"&&<em>{overview?.total_claims||0}</em>}</button>)}
      <div className="sidebar-spacer"/>
      <div className="integrity-card"><div className="integrity-icon"><ShieldCheck size={17}/></div><b>Evidence integrity</b><p>Claims only verify when their cited passage supports the complete statement.</p><div className="integrity-link"><span className="live-dot"/>Deterministic rules active</div></div>
      <div className="profile"><div className="avatar">EX</div><div><b>EVIDENCE-X</b><small>Open-source edition</small></div><span className="profile-dots">···</span></div>
    </aside>
    <main className="main">
      <header className="topbar"><div className="crumb">Evidence workspace <ChevronRight size={14}/><b>{tab}</b></div><div className="top-actions"><span className="api-state"><i/> API connected</span><button className="icon-button" onClick={()=>void load()} aria-label="Refresh"><RefreshCw size={16}/></button><div className="avatar small">EX</div></div></header>
      <div className="content">
        {error&&<div className="error-banner"><AlertTriangle size={16}/><span>{error}{error.includes("fetch")&&" Start the backend with uvicorn app.main:app --reload from the backend directory."}</span><button onClick={()=>setError("")}><X size={15}/></button></div>}
        <div className="page-heading"><div><div className="eyebrow"><Sparkles size={13}/> EVIDENCE RELIABILITY LAYER</div><h1>{tab==="Overview"?"Evidence intelligence":tab==="Claims"?"Claims explorer":"Evidence registry"}</h1><p>{tab==="Overview"?"Monitor claim quality, source drift, and evidence conflicts across your agent memory.":tab==="Claims"?"Inspect claims, supporting passages, and their verification history.":"Track source revisions and see which claims depend on each document."}</p></div><div className="heading-actions"><button className="button secondary" onClick={()=>setModal("source")}><Plus size={16}/> Add source</button><button className="button primary" onClick={()=>setModal("claim")}><Plus size={16}/> New claim</button></div></div>
        {tab==="Overview"&&<div className="metric-grid">{metrics.map(m=><div className="metric-card" key={m.label}><div className={`metric-icon ${m.tone}`}>{m.icon}</div><div className="metric-label">{m.label}<span>{m.label==="Stale"?<ArrowUpRight size={13}/>:m.label==="Verified"?<ArrowUpRight size={13}/>:<ArrowDownRight size={13}/>}</span></div><div className="metric-value">{m.value}</div><div className="metric-note">{m.note}</div></div>)}</div>}
        <div className="section-row"><div><h2>{tab==="Sources"?"Source registry":tab==="Claims"?"All claims":"Recent claims"}</h2><p>{tab==="Sources"?`${sources.length} registered documents with revision tracking`:`${claims.length} claims in the evidence ledger`}</p></div><div className="list-actions"><label className="search-box"><Search size={15}/><input value={search} onChange={e=>setSearch(e.target.value)} placeholder={tab==="Sources"?"Search sources":"Search claims…"}/></label>{tab!=="Sources"&&<select className="filter" value={filter} onChange={e=>setFilter(e.target.value)}><option value="ALL">All statuses</option>{["VERIFIED","NEEDS_REVIEW","STALE","CONTRADICTED","UNSUPPORTED"].map(s=><option key={s}>{s}</option>)}</select>}</div></div>
        {tab==="Sources"?<div className="source-grid">{sources.filter(s=>`${s.name} ${s.content}`.toLowerCase().includes(search.toLowerCase())).map(s=><article className="source-card" key={s.id}><div className="source-card-head"><div className="file-icon"><FileText size={18}/></div><span className="revision">REV {String(s.revision).padStart(2,"0")}</span></div><h3>{s.name}</h3><p className="source-excerpt">{s.content}</p><div className="hash-row"><Fingerprint size={13}/><span>SHA-256</span><code>{shortHash(s.content_hash)}</code><BadgeCheck size={13} className="hash-check"/></div><div className="source-card-foot"><span><GitBranch size={14}/>{s.linked_claims} linked claims</span><span>Updated {date(s.updated_at)}</span></div><div className="source-buttons"><button onClick={()=>updateSource(s)}>Edit source</button>{s.linked_claims>0&&<button onClick={()=>revalidate(s.id)}>Revalidate linked</button>}</div></article>)}
          {sources.length===0&&<Empty icon={<BookOpen/>} title="No sources registered" text="Add a source document to start building an auditable evidence trail." action={()=>setModal("source")}/>}</div>
        :<div className="work-grid"><div className="claim-table-wrap"><table><thead><tr><th>CLAIM</th><th>STATUS</th><th>SOURCES</th><th>UPDATED</th><th></th></tr></thead><tbody>{filtered.slice(0,10).map(c=><tr key={c.id} className={selected===c.id?"selected":""} onClick={()=>setSelected(c.id)}><td><div className="claim-title">{c.statement}</div><div className="claim-subject">{c.subject}</div></td><td><Badge status={c.status}/></td><td><span className="source-count"><FileCheck2 size={14}/>{c.evidence_count??c.evidence?.length??0} source{(c.evidence_count??c.evidence?.length??0)===1?"":"s"}</span></td><td className="muted">{date(c.updated_at)}</td><td><ChevronRight size={15} className="row-chevron"/></td></tr>)}</tbody></table>
          {filtered.length===0&&<Empty icon={<Layers3/>} title={claims.length?"No matching claims":"Your evidence ledger is empty"} text={claims.length?"Try changing the search or status filter.":"Register a source and create a claim to begin tracing evidence."} action={claims.length?undefined:()=>setModal("claim")}/>}
          {filtered.length>10&&<div className="table-footer">Showing 10 of {filtered.length} claims <button onClick={()=>setTab("Claims")}>View all claims <ChevronRight size={13}/></button></div>}</div>
          <aside className="detail-panel">{current?<><div className="detail-top"><div><div className="detail-label">CLAIM DETAIL</div><h3>{current.subject}</h3></div><button className="icon-button" onClick={()=>setSelected(null)}><X size={15}/></button></div><div className="detail-statement">{current.statement}</div><div className="detail-status"><Badge status={current.status}/><button className="button verify-button" onClick={()=>verify(current.id)} disabled={busy}><ShieldCheck size={14}/>{busy?"Checking…":"Verify claim"}</button></div>
            {current.contradictions?.length? <div className="conflict-box"><div><AlertTriangle size={15}/><b>Conflict detected</b></div>{current.contradictions.map((c,i)=><p key={i}>{c.explanation} <span>{c.certainty}</span></p>)}</div>:null}
            <div className="detail-section"><div className="detail-section-heading"><span><BookOpen size={15}/>Supporting evidence</span><span className="count-pill">{current.evidence?.length||0}</span></div>
              {current.evidence?.map(e=><div className="evidence-block" key={e.id}><div className="evidence-source"><div className="mini-file"><FileText size={14}/></div><div><b>{e.source_name}</b><small>{e.location||"Source passage"}</small></div><span className="revision">R{e.revision}</span></div><blockquote>“{e.quote}”</blockquote><div className="evidence-meta"><span><Fingerprint size={12}/>{shortHash(e.source_hash)}</span><span className={e.source_hash===e.current_hash?"hash-ok":"hash-changed"}>{e.source_hash===e.current_hash?"Hash matched":"Revision changed"}</span></div>{e.source_hash!==e.current_hash&&<button className="refresh-quote" onClick={()=>{const q=window.prompt("Enter the updated passage from this source:",e.current_content);if(q)void revalidate(e.source_id,current.id,q)}}>Update passage and revalidate <ChevronRight size={13}/></button>}</div>)}
              {!current.evidence?.length&&<p className="empty-inline">No evidence is linked to this claim.</p>}
            </div>
            <div className="detail-section"><button className="accordion-button" onClick={()=>setShowHistory(!showHistory)}><span><Clock3 size={15}/>Verification history</span><span className="count-pill">{current.history?.length||0}</span><ChevronRight size={15} className={showHistory?"rotate":""}/></button>
              {showHistory&&<div className="timeline">{current.history?.map((h,i)=><div className="timeline-item" key={i}><div className={`timeline-dot ${h.status.toLowerCase()}`}/><div><div className="timeline-title"><Badge status={h.status as Status}/><time>{date(h.created_at)}</time></div><p>{h.detail}</p></div></div>)}</div>}
            </div>
          </>:<div className="detail-empty"><div><Fingerprint size={25}/></div><b>Select a claim</b><p>Choose a claim to inspect its evidence chain and verification history.</p></div>}</aside>
        </div>}
        {tab==="Overview"&&<div className="bottom-grid"><section className="bottom-card"><div className="bottom-card-heading"><div><h3>Contradiction review</h3><p>Claims sharing a subject with conflicting values</p></div><span className={`count-pill ${contradictions.length?"alert-pill":""}`}>{contradictions.length}</span></div>
          {contradictions.slice(0,4).map((c,i)=><div className="contradiction-row" key={i}><div className="conflict-symbol"><AlertTriangle size={15}/></div><div><b>{String(c.subject)}</b><p>{String(c.statement_a)} <span>↔</span> {String(c.statement_b)}</p></div><span className="certainty">{String(c.certainty)}</span></div>)}
          {!contradictions.length&&<div className="quiet-empty"><BadgeCheck size={17}/>No conflicting claims detected.</div>}
        </section><section className="bottom-card"><div className="bottom-card-heading"><div><h3>Revalidation activity</h3><p>Recent verification and source change events</p></div><Activity size={16} className="heading-icon"/></div>
          {activity.slice(0,4).map((a,i)=><div className="activity-row" key={i}><div className={`activity-status ${a.status.toLowerCase()}`}>{a.status==="VERIFIED"?<BadgeCheck size={14}/>:a.status==="STALE"?<RefreshCw size={14}/>:<CircleHelp size={14}/>}</div><div className="activity-copy"><b>{a.subject}</b><p>{a.detail}</p></div><time>{date(a.created_at)}</time></div>)}
          {!activity.length&&<div className="quiet-empty"><Clock3 size={17}/>Verification events appear here as claims are checked.</div>}
        </section></div>}
        <footer className="page-footer"><span><ShieldCheck size={14}/> Evidence decisions are auditable and source-linked.</span><span>EVIDENCE-X <b>v0.1.0</b><i/>Open source</span></footer>
      </div>
    </main>
    {toast&&<div className="toast"><BadgeCheck size={16}/>{toast}</div>}
    {busy&&<div className="busy-indicator"><LoaderCircle size={15}/> Updating evidence record</div>}
    {modal&&<div className="modal-backdrop" onMouseDown={e=>{if(e.target===e.currentTarget)setModal(null)}}><form className="modal" onSubmit={modal==="source"?addSource:addClaim}><div className="modal-heading"><div><div className="eyebrow">{modal==="source"?"EVIDENCE REGISTRY":"CLAIM REGISTRY"}</div><h2>{modal==="source"?"Register source":"Create claim"}</h2></div><button type="button" className="icon-button" onClick={()=>setModal(null)}><X size={17}/></button></div>
      {modal==="source"?<><label>Source name<input required value={sourceName} onChange={e=>setSourceName(e.target.value)} placeholder="e.g. Product documentation v2"/></label><label>Source content<textarea required rows={7} value={sourceContent} onChange={e=>setSourceContent(e.target.value)} placeholder="Paste the source text to hash and preserve its revision…"/></label><p className="form-note"><Fingerprint size={14}/> A SHA-256 fingerprint and revision timestamp are stored automatically.</p></>
      :<><label>Subject<input required value={claimSubject} onChange={e=>setClaimSubject(e.target.value)} placeholder="e.g. Product integrations"/></label><label>Claim statement<input required value={claimText} onChange={e=>setClaimText(e.target.value)} placeholder="Use a precise, source-verifiable statement"/></label><label>Supporting source<select required value={claimSource} onChange={e=>setClaimSource(e.target.value)}><option value="">Choose a registered source</option>{sources.map(s=><option key={s.id} value={s.id}>{s.name}</option>)}</select></label><label>Exact supporting passage<textarea required rows={4} value={claimQuote} onChange={e=>setClaimQuote(e.target.value)} placeholder="Paste the exact passage from the source"/></label><p className="form-note"><ShieldCheck size={14}/> New claims start in Needs review until you run verification.</p></>}
      <div className="modal-actions"><button type="button" className="button secondary" onClick={()=>setModal(null)}>Cancel</button><button className="button primary" disabled={busy||modal==="claim"&&!sources.length}>{modal==="source"?"Register source":"Create claim"}</button></div>
    </form></div>}
  </div>;
}

function Empty({icon,title,text,action}:{icon:ReactNode;title:string;text:string;action?:()=>void}) {
  return <div className="empty-state"><div className="empty-icon">{icon}</div><h3>{title}</h3><p>{text}</p>{action&&<button className="button secondary" onClick={action}><Plus size={15}/> Get started</button>}</div>;
}
