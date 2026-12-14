import { resolve } from 'node:path'
import { createRequire } from 'node:module'

const require = createRequire(resolve(__dirname, '../web/package.json'))
const { defineConfig } = require('vitest/config')

export default defineConfig({
  test: {
    environment: 'jsdom',
    globals: true,
  },
})
