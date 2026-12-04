'use client';
import {useState} from 'react';
import {useRouter} from 'next/navigation';
import Layout from '../../components/Layout';
import {api} from '../../lib/api';

const SAMPLES = [
  {name:'GitHub', url:'https://docs.github.com/en/apps/oauth-apps/building-oauth-apps', useCase:'Let my AI agent read issues and create pull requests.'},
  {name:'Slack', url:'https://api.slack.com/authentication/oauth-v2', useCase:'Let my AI agent read messages in selected workspaces.'},
  {name:'Notion', url:'https://developers.notion.com/docs/authorization', useCase:'Let my AI agent read and update selected project pages.'},
];

export default function Investigate(){
  const [name,setName]=useState(''),[website,setWebsite]=useState(''),[useCase,setUseCase]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState(''),[progress,setProgress]=useState<string[]>([]);
  const router=useRouter();
  function selectSample(sample:any){setName(sample.name);setWebsite(sample.url);setUseCase(sample.useCase);setError('')}
  async function submit(e:React.FormEvent){e.preventDefault();setBusy(true);setError('');try{const g:any=await api('/investigate',{method:'POST',body:JSON.stringify({app_name:name,website,use_case:useCase})});setProgress((g.progress||[]).map((x:any)=>x.label));router.push(`/guides/${g.id}/share`)}catch(err:any){setError(err.message||'Research failed')}finally{setBusy(false)}}
  return <Layout><div className="eyebrow">Investigations / live provider research</div><h1 className="title serif">Investigate a new application</h1><p className="subtitle">Launch a source-backed research pass. If the provider cannot be established from public documentation, the guide will say so.</p><section className="sample-strip"><div><div className="eyebrow">Start with a sample</div><p className="muted">Prefilled research briefs for common provider patterns.</p></div><div className="sample-list">{SAMPLES.map(sample=><button className="sample-button" type="button" key={sample.name} onClick={()=>selectSample(sample)}><strong>{sample.name}</strong><span>Use sample →</span></button>)}</div></section><form className="form-grid" onSubmit={submit}><div className="field"><label>Application name</label><input required value={name} onChange={e=>setName(e.target.value)} placeholder="e.g. Freshworks" /></div><div className="field"><label>Website or developer portal URL</label><input required type="url" value={website} onChange={e=>setWebsite(e.target.value)} placeholder="https://developer.example.com" /></div><div className="field"><label>Use case <span className="muted">(optional)</span></label><textarea value={useCase} onChange={e=>setUseCase(e.target.value)} placeholder="Allow my agent to read customer support tickets..." /></div><button className="button accent" disabled={busy}>{busy?'Researching…':'Start research →'}</button></form>{error&&<p style={{color:'var(--accent)'}}>{error}</p>}{busy&&<div className="progress">{['Identifying provider','Finding developer documentation','Extracting OAuth requirements','Investigating scopes and redirect URIs','Checking verification requirements','Identifying possible blockers','Validating source evidence','Generating setup guide'].map((x,i)=><div className={progress.includes(x)?'done':''} key={x}>0{i+1} — {x}{progress.includes(x)?' ✓':''}</div>)}</div>}</Layout>
}
