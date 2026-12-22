import type { Request, Response, NextFunction } from 'express'

export function requireSession(req: Request, res: Response, next: NextFunction) {
  if (!req.headers.cookie?.includes('sid=')) return res.status(401).end()
  next()
}
