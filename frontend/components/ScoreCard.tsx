import React from 'react'

function scoreMeta(score: number) {
  if (score >= 80) return ['Critical', 'tone-critical']
  if (score >= 60) return ['High', 'tone-high']
  if (score >= 40) return ['Elevated', 'tone-medium']
  return ['Controlled', 'tone-low']
}

export function ScoreCard({ score = 0 }: { score?: number }) {
  const [label, tone] = scoreMeta(score)

  return (
    <section className="score-panel">
      <div className="score-head">
        <div>
          <div className="eyebrow">Exploitability index</div>
          <div className="score-reading">
            <span className={`score-value ${tone}`}>{score}</span>
            <span className="score-max">/100</span>
          </div>
        </div>
        <div className={`score-state ${tone}`}>{label}</div>
      </div>
      <div className="score-rule" />
      <p className="score-copy">Weighted view of authentication, authorization, input handling, data exposure and dependency signals. This is an architecture-level score, not an exploit-proof result.</p>
    </section>
  )
}
