import React from 'react'

function label(key: string) {
  return key.replaceAll('_', ' ').replace(/\b\w/g, (letter) => letter.toUpperCase())
}

function barTone(score: number) {
  if (score >= 80) return 'bar-critical'
  if (score >= 60) return 'bar-high'
  if (score >= 40) return 'bar-medium'
  return 'bar-low'
}

export function Heatmap({ breakdown = {} }: { breakdown?: Record<string, number> }) {
  const data = Object.entries(breakdown).sort((a, b) => b[1] - a[1])

  return (
    <section className="heatmap-panel">
      <div className="eyebrow mb-5">Risk vectors</div>
      <div className="heatmap-list">
        {data.map(([key, score]) => (
          <div key={key} className="heatmap-row">
            <span>{label(key)}</span>
            <div className="heatmap-track"><div className={`heatmap-fill ${barTone(score)}`} style={{ width: `${Math.min(score, 100)}%` }} /></div>
            <strong>{score}</strong>
          </div>
        ))}
      </div>
    </section>
  )
}
