// Native ES modules: the compiler checks types and emits browser-ready JS.
import { cpSync, mkdirSync, rmSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'
const root = join(dirname(fileURLToPath(import.meta.url)), '..')
const dist = join(root, 'dist')
const watch = process.argv.includes('--watch')
rmSync(dist, { recursive: true, force: true })
mkdirSync(join(dist, 'assets'), { recursive: true })
cpSync(join(root, 'public', 'fonts'), join(dist, 'assets', 'fonts'), { recursive: true })
cpSync(join(root, 'index.html'), join(dist, 'index.html'))
cpSync(join(root, 'styles', 'app.css'), join(dist, 'assets', 'styles.css'))
const compiler = join(root, 'node_modules', 'typescript', 'bin', 'tsc')
const args = [compiler, '-p', join(root, 'tsconfig.json'), '--noEmit', 'false', '--rootDir', join(root, 'src'), '--outDir', join(dist, 'assets')]
if (watch) args.push('--watch')
const result = spawnSync(process.execPath, args, { stdio: 'inherit' })
process.exit(result.status ?? 1)
