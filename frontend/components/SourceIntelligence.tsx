import React, { useMemo, useState } from 'react'
import type { AttackPath, SourceEvidence } from '../lib/types'

const categories: SourceEvidence['category'][] = ['route', 'auth', 'validation', 'database', 'external', 'dangerous', 'secret', 'config']

export function SourceIntelligence({ evidence = [], attackPaths = [] }: { evidence?: SourceEvidence[]; attackPaths?: AttackPath[] }) {
  const [filter, setFilter] = useState<'all' | SourceEvidence['category']>('all')
  const visible = useMemo(
    () => evidence.filter((item) => filter === 'all' || item.category === filter).slice(0, 70),
    [evidence, filter]
  )

  return (
    <section className="instrument source-intel">
      <div className="panel-head">
        <div>
          <div className="eyebrow">Source intelligence / inspected evidence</div>
          <h2>Evidence ledger & reachable review paths</h2>
        </div>
        <div className="panel-meta">{evidence.length} signals · {attackPaths.length} review paths</div>
      </div>

      <div className="source-intel-grid">
        <div className="evidence-pane">
          <div className="evidence-toolbar">
            <button className={filter === 'all' ? 'is-active' : ''} onClick={() => setFilter('all')}>all</button>
            {categories.map((category) => (
              <button key={category} className={filter === category ? 'is-active' : ''} onClick={() => setFilter(category)}>{category}</button>
            ))}
          </div>

          <div className="evidence-table">
            {visible.map((item, index) => (
              <article className={`evidence-row evidence-${item.severity}`} key={`${item.path}-${item.line}-${item.category}-${index}`}>
                <div className="evidence-ref">{item.path}:{item.line}</div>
                <div className="evidence-main">
                  <div className="evidence-title"><span>{item.category}</span>{item.title}</div>
                  <code>{item.evidence}</code>
                </div>
                <div className="evidence-confidence">{item.confidence}</div>
              </article>
            ))}
            {visible.length === 0 && <div className="empty-instrument">No source evidence in this category.</div>}
          </div>
        </div>

        <aside className="attack-pane">
          <div className="attack-pane-head">
            <div className="eyebrow">Resolved paths</div>
            <p>Entry files connected to sensitive sinks through inspected source and resolved local imports.</p>
          </div>
          <div className="attack-list">
            {attackPaths.slice(0, 12).map((path, index) => (
              <article className={`attack-path attack-${path.severity}`} key={`${path.entry_file}-${index}`}>
                <div className="attack-topline">
                  <span>{String(index + 1).padStart(2, '0')}</span>
                  <b>{path.risk_score}</b>
                  <em>{path.confidence} confidence</em>
                </div>
                <div className="attack-route">{path.method || 'ENTRY'} {path.route || path.entry_file}</div>
                <PathChain steps={path.steps} />
                <div className="attack-flags">
                  <span className={path.auth_observed ? 'observed' : 'missing'}>AUTH {path.auth_observed ? 'OBSERVED' : 'NOT OBSERVED'}</span>
                  <span className={path.validation_observed ? 'observed' : 'missing'}>VALIDATION {path.validation_observed ? 'OBSERVED' : 'NOT OBSERVED'}</span>
                  {path.sink_type && <span className="sink">SINK {path.sink_type.toUpperCase()}</span>}
                </div>
                <p>{path.rationale}</p>
              </article>
            ))}
            {attackPaths.length === 0 && <div className="empty-instrument">No source-assisted entry-to-sink path was resolved.</div>}
          </div>
        </aside>
      </div>
    </section>
  )
}

function PathChain({ steps }: { steps: string[] }) {
  if (!steps.length) return null
  return (
    <div className="path-chain">
      {steps.map((step, index) => (
        <React.Fragment key={`${step}-${index}`}>
          <span title={step}>{step.split('/').pop()}</span>
          {index < steps.length - 1 && <i>→</i>}
        </React.Fragment>
      ))}
    </div>
  )
}
