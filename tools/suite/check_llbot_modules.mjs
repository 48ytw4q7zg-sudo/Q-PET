/** Import the actual server packages before any listener, account or QQ session.
 *
 * This runs in a separate Node process using the deployed package layout. It
 * catches missing production peers and accidentally selected browser modules
 * immediately, before building the other components or entering a login flow.
 */
import assert from 'node:assert/strict'
import { readFileSync, existsSync } from 'node:fs'
import path from 'node:path'
import { pathToFileURL } from 'node:url'

const root = path.resolve(process.argv[2] ?? '')
if (!process.argv[2] || !existsSync(path.join(root, 'llbot.js'))) {
  throw new Error('Supply the locally built LLBot directory containing llbot.js')
}
const shared = ['@luckylillia-dev/plugin-sdk', '@luckylillia/plugin-sdk', 'cordis', 'cosmokit',
  'schemastery', '@standard-schema/spec', '@satorijs/element', '@satorijs/protocol']
for (const name of ['@luckylillia-dev/plugin-nt-protocol', '@luckylillia-dev/plugin-onebot11']) {
  const directory = path.join(root, 'data/plugins', name)
  const metadata = JSON.parse(readFileSync(path.join(directory, 'package.json'), 'utf8'))
  assert.equal(metadata.name, name, 'The local plugin package identity changed')
  for (const specifier of shared) {
    assert.equal(existsSync(path.join(directory, 'node_modules', specifier)), false,
      `Duplicate host module in ${name}: ${specifier}`)
  }
  const loaded = await import(pathToFileURL(path.join(directory, 'lib/index.js')).href)
  assert.equal(typeof loaded.apply, 'function', `${name} is missing its server entry`)
  assert.ok(loaded.Config, `${name} did not load its configuration schema`)
  console.log(`PASS actual local server import: ${name}@${metadata.version}`)
}
assert.equal(typeof globalThis.window, 'undefined', 'Server module imports must not install browser globals')
