import { cpSync, mkdirSync, writeFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const __dirname = dirname(fileURLToPath(import.meta.url))
const root = resolve(__dirname, '..')
const dist = resolve(root, 'dist')
const require = createRequire(resolve(root, '../web/package.json'))
const esbuild = require('esbuild')

mkdirSync(dist, { recursive: true })

await esbuild.build({
  entryPoints: {
    background: resolve(root, 'src/background/serviceWorker.ts'),
    content: resolve(root, 'src/content/index.ts'),
    popup: resolve(root, 'src/popup/main.tsx'),
    options: resolve(root, 'src/options/main.tsx'),
  },
  outdir: dist,
  bundle: true,
  nodePaths: [resolve(root, '../web/node_modules')],
  format: 'esm',
  platform: 'browser',
  target: ['chrome120', 'edge120'],
  jsx: 'automatic',
  minify: true,
  sourcemap: false,
  define: {
    'process.env.NODE_ENV': '"production"',
  },
})

cpSync(resolve(root, 'manifest.json'), resolve(dist, 'manifest.json'))

writeFileSync(
  resolve(dist, 'popup.html'),
  `<!doctype html>\n<html lang="en"><head><meta charset="UTF-8" /><title>Rooman Trust Vault</title></head><body><div id="root"></div><script type="module" src="./popup.js"></script></body></html>\n`,
  'utf-8',
)
writeFileSync(
  resolve(dist, 'options.html'),
  `<!doctype html>\n<html lang="en"><head><meta charset="UTF-8" /><title>Rooman Trust Vault · Options</title></head><body><div id="root"></div><script type="module" src="./options.js"></script></body></html>\n`,
  'utf-8',
)

console.log('Built Rooman Trust MV3 browser extension -> dist/')
