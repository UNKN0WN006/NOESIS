import React, { useState } from 'react'
import { SeverityBadge } from './SeverityBadge'
import type { DataFlow, EntryPoint, PrivilegeIssue } from '../lib/types'

export function RiskList({
  entryPoints = [],
  dataFlows = [],
  privilegeIssues = [],
}: {
  entryPoints?: EntryPoint[]
  dataFlows?: DataFlow[]
  privilegeIssues?: PrivilegeIssue[]
}) {
  return (
    <div className="grid gap-5 xl:grid-cols-2">
      <section className="glass rounded-[26px] p-7">
        <div className="mb-6 flex items-center justify-between">
          <div className="eyebrow">Entry points</div>
          <span className="report-count">{entryPoints.length} observed</span>
        </div>
        <div className="space-y-3">
          {entryPoints.map((entry) => (
            <div key={`${entry.path}-${entry.handler}`} className="report-card-row">
              <div className="min-w-0">
                <div className="report-path">{entry.path}</div>
                <div className="report-meta">handler: {entry.handler} · auth: {entry.auth || 'not observed'}</div>
              </div>
              <SeverityBadge level={entry.risk_level} />
            </div>
          ))}
          {entryPoints.length === 0 && <EmptyState text="No entry point candidates were identified. This is common for libraries, utilities or repos without obvious web/API interfaces." />}
        </div>
      </section>

      <section className="glass rounded-[26px] p-7">
        <div className="mb-6 flex items-center justify-between">
          <div className="eyebrow">Data movement</div>
          <span className="report-count">{dataFlows.length} paths</span>
        </div>
        <div className="space-y-3">
          {dataFlows.map((flow, index) => (
            <div key={`${flow.from}-${flow.to}-${index}`} className="report-card-block">
              <div className="flex items-center justify-between gap-3">
                <SeverityBadge level={flow.risk_level} />
                <span className={`report-flag ${flow.validation ? 'flag-safe' : 'flag-alert'}`}>
                  {flow.validation ? 'validation observed' : 'validation not observed'}
                </span>
              </div>
              <div className="report-flow"><span>{flow.from}</span><i>→</i><span>{flow.to}</span></div>
            </div>
          ))}
          {dataFlows.length === 0 && <EmptyState text="No cross-component data paths were inferred from the currently available structure and source evidence." />}
        </div>
      </section>

      <section className="glass rounded-[26px] p-7 xl:col-span-2">
        <div className="mb-6 flex items-center justify-between">
          <div className="eyebrow">Boundary findings</div>
          <span className="report-count">{privilegeIssues.length} findings</span>
        </div>
        <div className="grid gap-4 lg:grid-cols-2">
          {privilegeIssues.map((issue, index) => <IssueItem key={`${issue.component}-${index}`} issue={issue} />)}
          {privilegeIssues.length === 0 && <EmptyState text="No privilege-boundary findings were produced. That can mean the repo is simple, the relevant logic is outside the inspected scope, or stronger manual review is still needed." />}
        </div>
      </section>
    </div>
  )
}

function IssueItem({ issue }: { issue: PrivilegeIssue }) {
  const [open, setOpen] = useState(false)
  return (
    <article className="report-card-block">
      <div className="flex items-start justify-between gap-4">
        <div>
          <div className="report-meta">{issue.component}</div>
          <p className="mt-3 text-base leading-7 text-slate-200">{issue.issue}</p>
        </div>
        <SeverityBadge level={issue.severity} />
      </div>
      {issue.rationale && (
        <>
          <button type="button" onClick={() => setOpen(!open)} className="detail-toggle">
            {open ? 'hide rationale −' : 'show rationale +'}
          </button>
          {open && <p className="detail-copy">{issue.rationale}</p>}
        </>
      )}
    </article>
  )
}

function EmptyState({ text }: { text: string }) {
  return <div className="empty-note">{text}</div>
}
