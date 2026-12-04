import Link from 'next/link'
import Layout from '../../../../components/Layout'
import { api } from '../../../../lib/api'

function List({ items }: { items: any[] }) {
  const safe = Array.isArray(items) ? items : []
  return <ul>{safe.map((x: any, i: number) => <li key={i}>{typeof x === 'string' ? x : <><b>{x.item || x.title || x.name || x.step}</b> — {x.requirement || x.purpose || x.cause || x.instructions || x.resolution || x.description || ''}{x.source && <a className="mono" href={x.source} target="_blank"> Source ↗</a>}</>}</li>)}</ul>
}

function TestingSteps({ items }: { items: any[] }) {
  const safe = Array.isArray(items) ? items : []
  return <ol>{safe.map((x: any, i: number) => <li key={i}>{typeof x === 'string' ? x : <>{x.step || x.title || x.instructions || x.description || 'Could not verify this testing step.'}{x.source_url && <a className="mono" href={x.source_url} target="_blank"> Source ↗</a>}</>}</li>)}</ol>
}

export default async function Share({ params }: { params: { id: string } }) {
  const g = await api<any>(`/guides/${params.id}`)
  const po = g.provider_overview || {}
  const configuration = Array.isArray(g.oauth_configuration) ? g.oauth_configuration : Object.entries(g.oauth_configuration || {}).map(([setting, details]) => ({ setting, details }))
  return <Layout>
    <div className="eyebrow">Investigation complete / guide first</div>
    <div className="topbar"><div><h1 className="title serif">{g.app_name} OAuth readiness</h1><p className="subtitle">Review the researched requirements first, then open the checklist when you are ready to execute.</p></div><Link className="button accent" href={`/guides/${params.id}`}>Open setup workspace →</Link></div>
    <div className="guide-grid"><article>
      <div className="guide-header"><p className="subtitle">{g.overview}</p><div className="facts"><div className="fact"><label>Provider</label><strong>{g.provider}</strong></div><div className="fact"><label>Difficulty</label><strong>{g.difficulty || 'To be assessed'}</strong></div><div className="fact"><label>Active effort</label><strong>{g.active_effort || 'Unknown'}</strong></div><div className="fact"><label>External wait</label><strong>{g.approval_wait || 'Not publicly specified'}</strong></div></div></div>
      <section className="section"><h2>Provider overview</h2><div className="copy"><p>{po.enables || g.overview}</p><p><b>Developer portal:</b> <a href={po.developer_portal_url || g.website} target="_blank">{po.developer_portal_url || g.website}</a></p><p><b>OAuth documentation:</b> <a href={po.oauth_documentation_url || g.website} target="_blank">{po.oauth_documentation_url || g.website}</a></p><p><b>Flow:</b> {po.oauth_flow || 'Unknown'}</p><p><b>Own app required:</b> {po.own_oauth_application || 'Unknown'}</p><p><b>Managed OAuth:</b> {po.managed_oauth || 'Unknown'}</p></div></section>
      <section className="section"><h2>Prerequisites</h2><div className="copy"><List items={g.prerequisites} /></div></section>
      <section className="section"><h2>OAuth configuration</h2><div className="config">{configuration.map((x: any, i: number) => <div className="config-row" key={i}><b>{x.setting || x.name}</b><span><strong>{x.what || ''}</strong><br />{x.details || x.provider_details || x.value || ''}{x.source && <><br /><a className="mono" href={x.source} target="_blank">Source ↗</a></>}</span></div>)}</div></section>
      <section className="section"><h2>Scopes and permissions</h2><div className="steps">{(g.scopes || []).map((s: any, i: number) => <div className="step" key={i}><div className="step-no">{String(i + 1).padStart(2, '0')}</div><div><h3>{s.name}</h3><p>{s.purpose}</p><p className="muted">{s.required} {s.recommendation}</p></div>{s.source && <a className="muted" href={s.source} target="_blank">↗</a>}</div>)}</div></section>
      <section className="section"><h2>Complete setup guide</h2><div className="steps">{(g.setup_steps || []).map((s: any, i: number) => <div className="step" key={i}><div className="step-no">{String(s.number || i + 1).padStart(2, '0')}</div><div><h3>{s.title}</h3><p><b>Where:</b> {s.where}</p><p>{s.instructions || s.explanation}</p><p><b>Configure:</b> {s.values || ''}</p><p><b>Expected result:</b> {s.expected_result || ''}</p><p className="muted">{s.common_mistakes || ''} · {s.effort || ''}</p></div>{s.source_url && <a className="muted" href={s.source_url} target="_blank">↗</a>}</div>)}</div></section>
      <section className="section"><h2>Verification, approval and testing</h2><div className="copy"><p><b>Development:</b> {g.verification?.development || g.verification?.required}</p><p><b>Public distribution:</b> {g.verification?.public || g.verification?.conditions}</p><p><b>Submission:</b> {g.verification?.submission}</p><p><b>Restrictions:</b> {g.verification?.restrictions}</p><TestingSteps items={g.testing_steps} /></div></section>
    </article><aside><div className="side-card"><h3>Common blockers</h3><List items={g.blockers} /></div><div className="side-card"><h3>Evidence</h3>{(g.sources || []).map((s: any) => <a className="source" href={s.url} target="_blank" key={s.url}>{s.title}<small>{s.source_type} · {s.verification_status}<br />{s.supports}</small></a>)}</div><div className="side-card"><h3>Uncertainty</h3><List items={g.uncertainties} /></div></aside></div>
  </Layout>
}
