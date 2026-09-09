import React, { useState } from 'react'
import { useRouter } from 'next/router'

const signals = [
  ['01', 'Surface', 'Entry points, handlers and interfaces that define the visible attack surface.'],
  ['02', 'Flow', 'Imports, data movement and trust boundaries traced across the repository structure.'],
  ['03', 'Action', 'A remediation queue tied back to the files and evidence that produced the finding.'],
]

const modes = [
  ['Best fit', 'public repositories, internal code review, architecture triage'],
  ['Evidence base', 'GitHub tree metadata + bounded source inspection'],
  ['Use boundary', 'authorized review only — not a replacement for a manual pentest'],
]

function isGitHubRepo(value: string) {
  try {
    const url = new URL(value)
    const parts = url.pathname.split('/').filter(Boolean)
    return url.protocol === 'https:' && url.hostname === 'github.com' && parts.length === 2
  } catch {
    return false
  }
}

export default function Home() {
  const router = useRouter()
  const [repo, setRepo] = useState('')
  const [error, setError] = useState('')

  async function submit(event: React.FormEvent) {
    event.preventDefault()
    const value = repo.trim()

    if (!isGitHubRepo(value)) {
      setError('Use a GitHub repository URL, for example https://github.com/org/repo')
      return
    }

    sessionStorage.setItem('noesis_repo_url', value)
    sessionStorage.removeItem('noesis_result')
    setError('')
    await router.push('/loading')
  }

  return (
    <main className="home-page">
      <div className="home-shell">
        <nav className="home-nav">
          <div className="brand-lockup">
            <div className="noesis-mark">N∴</div>
            <div>
              <div className="brand-line">NOESIS <span>ANALYST WORKSTATION</span></div>
              <div className="repo-line">structure / exploitability intelligence</div>
            </div>
          </div>
          <div className="home-status"><span className="status-dot" /> public-repo scan mode</div>
        </nav>

        <section className="home-hero">
          <div className="home-copy">
            <p className="eyebrow">Repository intelligence / operator brief</p>
            <h1>Read the architecture before chasing the vulnerability.</h1>
            <p className="home-lead">
              NOESIS maps entry surfaces, trust boundaries, file weight and risky data movement, then turns those relationships into an inspectable engineering report with evidence and a remediation queue.
            </p>

            <div className="home-signal-grid">
              {signals.map(([index, title, copy]) => (
                <article key={index} className="signal-card">
                  <span>{index}</span>
                  <h2>{title}</h2>
                  <p>{copy}</p>
                </article>
              ))}
            </div>

            <div className="home-operating-band">
              {modes.map(([title, copy]) => (
                <div key={title} className="operating-chip">
                  <span>{title}</span>
                  <strong>{copy}</strong>
                </div>
              ))}
            </div>
          </div>

          <div className="home-side">
            <section className="home-console">
              <div className="console-head">
                <div>
                  <div className="eyebrow">New analysis</div>
                  <h2>Select a public GitHub repository</h2>
                </div>
                <span className="home-pill">ready</span>
              </div>

              <form onSubmit={submit} className="console-form">
                <label htmlFor="repo" className="eyebrow">Repository URL</label>
                <input
                  id="repo"
                  value={repo}
                  onChange={(event) => setRepo(event.target.value)}
                  className="field"
                  placeholder="https://github.com/organization/repository"
                  autoComplete="off"
                  spellCheck={false}
                />
                <div className="field-help">Only public GitHub repository roots are accepted in this interface.</div>
                <div className="form-error">{error}</div>
                <button className="button-primary" type="submit">
                  Begin architecture scan
                  <span>↗</span>
                </button>
              </form>

              <div className="console-grid">
                <div>
                  <span>Input</span>
                  <strong>GitHub tree, component structure, bounded source evidence</strong>
                </div>
                <div>
                  <span>Output</span>
                  <strong>Attack-surface map, file-mass view, evidence ledger and remediation queue</strong>
                </div>
              </div>
            </section>

            <section className="ops-brief">
              <div className="eyebrow">Operational note</div>
              <h3>Designed as a triage and review tool, not as blind exploit automation.</h3>
              <ul>
                <li>Useful for architecture review, secure-code triage, public-repo exploration and authorized internal assessment.</li>
                <li>Findings remain evidence-backed heuristics and should be verified before treating them as confirmed vulnerabilities.</li>
                <li>Best used by developers, reviewers or security teams working on repositories they own or are allowed to inspect.</li>
              </ul>
            </section>
          </div>
        </section>
      </div>
    </main>
  )
}
