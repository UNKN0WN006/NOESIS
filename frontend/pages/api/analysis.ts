import type { NextApiRequest, NextApiResponse } from 'next'
import { sampleAnalysisResult } from '../../lib/sample-data'

const backend = process.env.BACKEND_URL || 'http://localhost:8000'
const demoMode = process.env.NOESIS_DEMO_MODE === 'true'

async function backendFetch(path: string, options?: RequestInit) {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), 10000)

  try {
    return await fetch(`${backend}${path}`, { ...options, signal: controller.signal })
  } finally {
    clearTimeout(timer)
  }
}

async function passResponse(source: Response, res: NextApiResponse) {
  const body = await source.text()
  res.status(source.status)
  res.setHeader('Content-Type', source.headers.get('content-type') || 'application/json')
  return res.send(body)
}

export default async function handler(req: NextApiRequest, res: NextApiResponse) {
  if (demoMode) return handleDemo(req, res)

  try {
    if (req.method === 'POST') {
      const repoUrl = req.body?.repo_url
      if (!repoUrl) return res.status(400).json({ error: 'repo_url is required' })

      const response = await backendFetch('/api/analyze', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ repo_url: repoUrl }),
      })
      return passResponse(response, res)
    }

    if (req.method === 'GET') {
      const sessionId = typeof req.query.session_id === 'string' ? req.query.session_id : ''
      if (!sessionId) return res.status(400).json({ error: 'session_id is required' })

      const action = req.query.action === 'result' ? 'result' : 'progress'
      const response = await backendFetch(`/api/analyze/${encodeURIComponent(sessionId)}/${action}`)
      return passResponse(response, res)
    }

    return res.status(405).json({ error: 'Method not allowed' })
  } catch (error) {
    const message = error instanceof Error ? error.message : 'Backend request failed'
    return res.status(502).json({ error: `NOESIS backend unavailable: ${message}` })
  }
}

function handleDemo(req: NextApiRequest, res: NextApiResponse) {
  if (req.method === 'POST') {
    return res.status(200).json({ session_id: 'sample', status: 'completed' })
  }

  if (req.method === 'GET' && req.query.action === 'result') {
    return res.status(200).json(sampleAnalysisResult)
  }

  if (req.method === 'GET') {
    return res.status(200).json({
      session_id: 'sample',
      status: 'completed',
      progress: 100,
      stage: 'Demo report ready',
      log_lines: [
        { timestamp: new Date().toISOString(), level: 'info', message: 'Demo mode: loaded deterministic sample analysis' },
      ],
    })
  }

  return res.status(405).json({ error: 'Method not allowed' })
}
