import { readdirSync, rmSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'
const root = join(dirname(fileURLToPath(import.meta.url)), '..')
const out = join(root, '.test-build')
rmSync(out, { recursive: true, force: true })
const compiled = spawnSync(process.execPath, [join(root, 'node_modules/typescript/bin/tsc'), '-p', join(root, 'tsconfig.test.json'), '--noEmit', 'false', '--rootDir', root, '--outDir', out], { stdio: 'inherit' })
if (compiled.status !== 0) process.exit(compiled.status ?? 1)
const files = readdirSync(join(out, 'tests')).filter((f) => f.endsWith('.test.js')).map((f) => join(out, 'tests', f))
const result = spawnSync(process.execPath, ['--test', ...files], { stdio: 'inherit' })
rmSync(out, { recursive: true, force: true })
process.exit(result.status ?? 1)
