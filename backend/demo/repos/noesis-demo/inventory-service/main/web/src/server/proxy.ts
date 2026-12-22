import express from 'express'
import { requireSession } from './session'

const router = express.Router()

router.get('/healthz', (_req, res) => res.json({ ok: true }))
router.post('/proxy/items', requireSession, async (req, res) => {
  const upstream = await fetch(`${process.env.API_URL}/items/`, { method: 'POST', body: JSON.stringify(req.body) })
  res.status(upstream.status).send(await upstream.text())
})

export default router
