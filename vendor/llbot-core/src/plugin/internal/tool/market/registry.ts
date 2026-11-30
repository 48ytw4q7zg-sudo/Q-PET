import { createHash } from 'node:crypto'
import { compareVersions, satisfies } from 'compare-versions'

export interface PackageManifest {
  name: string
  version: string
  description?: string
  keywords?: string[]
  dependencies?: Record<string, string>
  optionalDependencies?: Record<string, string>
  peerDependencies?: Record<string, string>
  peerDependenciesMeta?: Record<string, { optional?: boolean }>
  bundleDependencies?: string[] | boolean
  bundledDependencies?: string[] | boolean
  os?: string[]
  cpu?: string[]
  libc?: string[]
  engines?: Record<string, string>
  deprecated?: string
  /** Abbreviated documents only; full ones have `scripts` */
  hasInstallScript?: boolean
  scripts?: Record<string, string>
  /** Full documents only */
  llbot?: unknown
}

export interface PackageVersion extends PackageManifest {
  dist: { tarball: string; integrity?: string; shasum?: string }
}

export interface Packument {
  name: string
  'dist-tags': Record<string, string>
  versions: Record<string, PackageVersion>
}

/**
 * What a document is fetched for, which decides the registries' order:
 * - `latest`: which versions there are, e.g. whether an update is out. The main registry (npm itself) first; when
 *   it cannot answer, the mirror with the newest `latest`, since a mirror may not have synced yet
 * - `install`: a version already chosen, or one to install: the mirrors first (faster where npm is slow), the
 *   main registry last
 */
export type Lookup = 'latest' | 'install'

/** What the installer needs of a registry; tests give it one in memory */
export interface RegistryClient {
  /**
   * `full`: the whole package.json of each version (custom fields like `llbot`), instead of what installs need.
   * `need`: what the document must contain, e.g. a version just published: with several registries, one that
   * lacks it (a mirror not synced yet) is passed over for the next.
   */
  packument(name: string, full?: boolean, need?: (document: Packument) => boolean, lookup?: Lookup): Promise<Packument>
  /** Checked against `dist.integrity` / `dist.shasum` */
  tarball(version: PackageVersion, maxBytes?: number, onProgress?: (loaded: number, total?: number) => void): Promise<Buffer>
}

export class RegistryError extends Error {
  constructor(message: string, readonly status?: number, readonly proxy?: string) {
    super(message)
  }
}

/** An integrity failure must never silently switch to a different publication. */
export class IntegrityError extends RegistryError {}

const proxyHint = (proxy?: string) => proxy ? `（经代理 ${proxy}，请检查代理设置）` : ''

function proxyOf(error: unknown): string | undefined {
  const proxy = (error as { proxy?: unknown } | undefined)?.proxy
  return typeof proxy === 'string' && proxy ? proxy : undefined
}

const ABBREVIATED = 'application/vnd.npm.install-v1+json; q=1.0, application/json; q=0.8, */*'

export type Fetch = (url: string, init?: RequestInit) => Promise<Response>

export class Registry implements RegistryClient {
  /** `fetch`: the market passes `ctx.http`'s, so that the builtin proxy applies */
  constructor(readonly url: string, private readonly fetch: Fetch = (url, init) => globalThis.fetch(url, init)) {}

  packument(name: string, full = false): Promise<Packument> {
    return this.json<Packument>(`${base(this.url)}/${name.replace('/', '%2f')}`, full ? 'application/json' : ABBREVIATED, `package ${name}`)
  }

  async tarball(version: PackageVersion, maxBytes?: number, onProgress?: (loaded: number, total?: number) => void): Promise<Buffer> {
    try {
      const response = await this.fetch(version.dist.tarball, { signal: AbortSignal.timeout(120_000) })
      if (!response.ok) throw new RegistryError(`${version.name}@${version.version}: ${response.status} fetching ${version.dist.tarball}`, response.status)
      const data = maxBytes !== undefined
        ? await boundedBody(response, maxBytes, onProgress)
        : onProgress ? await streamBody(response, onProgress) : Buffer.from(await response.arrayBuffer())
      verify(data, version)
      return data
    } catch (e) {
      if (e instanceof IntegrityError) throw new IntegrityError(`${version.name}@${version.version}: cannot download ${version.dist.tarball}: ${e.message}`)
      if (e instanceof RegistryError) throw e
      const proxy = proxyOf(e)
      throw new RegistryError(`${version.name}@${version.version}: cannot download ${version.dist.tarball}: ${reasonOf(e)}${proxyHint(proxy)}`, undefined, proxy)
    }
  }

  private async json<T>(url: string, accept: string, what: string): Promise<T> {
    let response: Response
    try {
      response = await this.fetch(url, { headers: { accept }, signal: AbortSignal.timeout(30_000) })
    } catch (e) {
      const proxy = proxyOf(e)
      throw new RegistryError(`${what}: cannot reach ${new URL(url).origin}: ${reasonOf(e)}${proxyHint(proxy)}`, undefined, proxy)
    }
    if (response.status === 404) throw new RegistryError(`${what} not found on ${new URL(url).origin}`, 404)
    if (!response.ok) throw new RegistryError(`${what}: ${new URL(url).origin} answered ${response.status}`, response.status)
    try {
      return await response.json() as T
    } catch (e) {
      throw new RegistryError(`${what}: invalid response from ${new URL(url).origin}: ${reasonOf(e)}`)
    }
  }
}

const base = (url: string) => url.replace(/\/+$/, '')

/** How long a registry that could not be reached is tried only after the others. */
const RETRY_AFTER = 5 * 60_000

/** No answer at all, or a server-side one: worth trying elsewhere first for a while, unlike a 404. */
const unreachable = (error: RegistryError) => error.status === undefined || error.status === 429 || error.status >= 500

/**
 * The main registry (npm itself) and its mirrors. Which versions there are is asked of the main registry first:
 * a mirror may lag behind it. What gets installed comes from the mirrors first: they are faster where npm is
 * slow, and a version is the same file wherever it is. A registry that cannot be reached is tried last for a
 * while, so a dead one does not cost a timeout on every request. Tarballs are checked against the integrity of
 * the document they came from, so a mirror cannot substitute one.
 */
export class Registries implements RegistryClient {
  /** The main registry first, then the mirrors */
  readonly registries: readonly Registry[]
  private readonly down = new Map<Registry, number>()

  constructor(urls: readonly string[], fetch?: Fetch) {
    const unique = [...new Set(urls.map(base))]
    if (!unique.length) throw new Error('at least one npm registry is needed')
    this.registries = unique.map(url => new Registry(url, fetch))
  }

  /** The order for a lookup, with the ones that recently could not be reached moved to the end */
  ordered(lookup: Lookup = 'latest'): Registry[] {
    const [main, ...mirrors] = this.registries
    const preferred = lookup === 'install' ? [...mirrors, main] : [main, ...mirrors]
    return [...preferred.filter(registry => this.healthy(registry)), ...preferred.filter(registry => !this.healthy(registry))]
  }

  private healthy(registry: Registry): boolean {
    return !((this.down.get(registry) ?? 0) > Date.now())
  }

  async packument(name: string, full = false, need?: (document: Packument) => boolean, lookup: Lookup = 'latest'): Promise<Packument> {
    if (lookup === 'latest' && !need) return this.newest(name, full)
    const errors: RegistryError[] = []
    let incomplete: Packument | undefined
    for (const registry of this.ordered(lookup)) {
      try {
        const document = await registry.packument(name, full)
        this.down.delete(registry)
        if (!need || need(document)) return document
        incomplete ??= document
      } catch (e) {
        if (e instanceof IntegrityError) throw e
        errors.push(this.failed(registry, e))
      }
    }
    // Nobody has what is needed: the first document lets the caller say what exactly is missing
    if (incomplete) return incomplete
    throw combine(errors)
  }

  /**
   * The main registry's document; when it cannot answer, the one with the newest `latest` of the mirrors, which are
   * asked together. Registries that recently could not be reached are only asked when the others cannot answer.
   */
  private async newest(name: string, full: boolean): Promise<Packument> {
    const [main, ...mirrors] = this.registries
    const errors: RegistryError[] = []
    const ask = async (registry: Registry) => {
      try {
        const document = await registry.packument(name, full)
        this.down.delete(registry)
        return document
      } catch (e) {
        errors.push(this.failed(registry, e))
      }
    }
    const mainUp = this.healthy(main)
    if (mainUp) {
      const document = await ask(main)
      if (document) return document
    }
    const later = [...mirrors.filter(registry => !this.healthy(registry)), ...mainUp ? [] : [main]]
    for (const group of [mirrors.filter(registry => this.healthy(registry)), later]) {
      let best: Packument | undefined
      for (const document of await Promise.all(group.map(ask))) {
        if (document && (!best || newerLatest(document, best))) best = document
      }
      if (best) return best
    }
    throw combine(errors)
  }

  async tarball(version: PackageVersion, maxBytes?: number, onProgress?: (loaded: number, total?: number) => void): Promise<Buffer> {
    const errors: RegistryError[] = []
    for (const [url, registry] of this.tarballSources(version)) {
      try {
        return await registry.tarball({ ...version, dist: { ...version.dist, tarball: url } }, maxBytes, onProgress)
      } catch (e) {
        // Every npm mirror is checked against the same expected digest.
        errors.push(this.failed(registry, e))
      }
    }
    throw combine(errors)
  }

  /**
   * The same path on each registry, the mirrors first. A URL on another host (a CDN the document names) is tried
   * first, as that is where the file is
   */
  private tarballSources(version: PackageVersion): [string, Registry][] {
    const original = version.dist.tarball
    const owner = this.registries.find(registry => original.startsWith(registry.url + '/'))
    const path = owner
      ? original.slice(owner.url.length)
      : `/${version.name}/-/${version.name.split('/').pop()}-${version.version}.tgz`
    const order = this.ordered('install')
    const sources = new Map<string, Registry>(owner ? [] : [[original, order[0]]])
    for (const registry of order) if (!sources.has(registry.url + path)) sources.set(registry.url + path, registry)
    return [...sources]
  }

  private failed(registry: Registry, e: unknown): RegistryError {
    const error = e instanceof RegistryError ? e : new RegistryError(e instanceof Error ? e.message : String(e))
    if (unreachable(error)) this.down.set(registry, Date.now() + RETRY_AFTER)
    return error
  }
}

/** Whether a's `latest` is newer than b's; an invalid one never is */
function newerLatest(a: Packument, b: Packument): boolean {
  const left = a['dist-tags']?.latest
  const right = b['dist-tags']?.latest
  if (typeof left !== 'string') return false
  if (typeof right !== 'string') return true
  try {
    return compareVersions(left, right) > 0
  } catch {
    return false
  }
}

function combine(errors: RegistryError[]): RegistryError {
  const integrity = errors.find(error => error instanceof IntegrityError)
  if (integrity) return integrity
  if (errors.length === 1) return errors[0]
  const status = errors.every(error => error.status === 404) ? 404 : undefined
  const firstProxy = errors[0]?.proxy
  if (firstProxy && errors.every(error => error.proxy === firstProxy)) {
    const suffix = proxyHint(firstProxy)
    const parts = errors.map(error => error.message.endsWith(suffix) ? error.message.slice(0, -suffix.length) : error.message)
    return new RegistryError(`${parts.join('; ')}${suffix}`, status, firstProxy)
  }
  return new RegistryError(errors.map(error => error.message).join('; '), status)
}

/** Catalog downloads have a small limit, enforced before buffering the entire response. */
async function boundedBody(response: Response, maxBytes: number, onProgress?: (loaded: number, total?: number) => void): Promise<Buffer> {
  const totalHeader = Number(response.headers.get('content-length'))
  const total = Number.isFinite(totalHeader) && totalHeader > 0 ? totalHeader : undefined
  if (total !== undefined && total > maxBytes) {
    await response.body?.cancel()
    throw new RegistryError('目录包下载超过允许的大小')
  }
  const reader = response.body?.getReader()
  if (!reader) throw new RegistryError('目录包下载返回空响应')
  const chunks: Uint8Array[] = []
  let size = 0
  try {
    for (;;) {
      const { value, done } = await reader.read()
      if (done) break
      size += value.byteLength
      if (size > maxBytes) {
        await reader.cancel()
        throw new RegistryError('目录包下载超过允许的大小')
      }
      chunks.push(value)
      onProgress?.(size, total)
    }
  } finally {
    reader.releaseLock()
  }
  return Buffer.concat(chunks, size)
}

async function streamBody(response: Response, onProgress: (loaded: number, total?: number) => void): Promise<Buffer> {
  const totalHeader = Number(response.headers.get('content-length'))
  const total = Number.isFinite(totalHeader) && totalHeader > 0 ? totalHeader : undefined
  const reader = response.body?.getReader()
  if (!reader) {
    const data = Buffer.from(await response.arrayBuffer())
    onProgress(data.byteLength, total ?? data.byteLength)
    return data
  }
  const chunks: Uint8Array[] = []
  let size = 0
  try {
    for (;;) {
      const { value, done } = await reader.read()
      if (done) break
      size += value.byteLength
      chunks.push(value)
      onProgress(size, total)
    }
  } finally {
    reader.releaseLock()
  }
  return Buffer.concat(chunks, size)
}

const PACKAGE_NAME = /^(?:@[a-z0-9][a-z0-9._-]*\/)?[a-z0-9][a-z0-9._-]*$/
const EXACT_VERSION = /^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-((?:0|[1-9]\d*|\d*[A-Za-z-][0-9A-Za-z-]*)(?:\.(?:0|[1-9]\d*|\d*[A-Za-z-][0-9A-Za-z-]*))*))?(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$/

export function isPackageName(value: unknown): value is string {
  return typeof value === 'string' && value === value.trim() && value.length <= 214
    && PACKAGE_NAME.test(value) && value !== 'node_modules' && value !== 'favicon.ico'
}

/** Match the directory publisher's strict SemVer pins, never ranges or dist-tags. */
export function isExactVersion(value: unknown): value is string {
  return typeof value === 'string' && value === value.trim() && value.length <= 256 && EXACT_VERSION.test(value)
}

/** Down the cause chain: fetch() itself only says "fetch failed" */
function reasonOf(error: unknown): string {
  let cause = error as { message?: string; code?: string; cause?: unknown } | undefined
  while (cause?.cause) cause = cause.cause as typeof cause
  return cause?.code ?? cause?.message ?? String(error)
}

const STRENGTH = ['sha1', 'sha256', 'sha384', 'sha512']

/** Against the strongest hash of the SRI `dist.integrity`, else the sha1 `dist.shasum` */
export function verify(data: Buffer, version: PackageVersion) {
  const label = `${version.name}@${version.version}`
  const hashes = (version.dist.integrity ?? '').trim().split(/\s+/).flatMap((item) => {
    const dash = item.indexOf('-')
    const algorithm = item.slice(0, dash)
    return dash > 0 && STRENGTH.includes(algorithm) ? [{ algorithm, digest: item.slice(dash + 1).split('?')[0] }] : []
  })
  const strongest = hashes.sort((a, b) => STRENGTH.indexOf(b.algorithm) - STRENGTH.indexOf(a.algorithm))[0]
  if (strongest) {
    if (createHash(strongest.algorithm).update(data).digest('base64') !== strongest.digest) throw new IntegrityError(`${label}: tarball fails its ${strongest.algorithm} integrity check`)
    return
  }
  if (!version.dist.shasum) throw new IntegrityError(`${label}: the registry gives no checksum for the tarball`)
  if (createHash('sha1').update(data).digest('hex') !== version.dist.shasum.toLowerCase()) throw new IntegrityError(`${label}: tarball fails its sha1 check`)
}

/**
 * A dependency spec as the package to fetch and the range to pick from: `npm:<name>@<range>` aliases another
 * package. Git, file, link and URL specs are not supported.
 */
export function parseSpec(alias: string, spec: string): { name: string; range: string } {
  if (spec.startsWith('npm:')) {
    const rest = spec.slice(4)
    const at = rest.lastIndexOf('@')
    return at > 0 ? { name: rest.slice(0, at), range: rest.slice(at + 1) || 'latest' } : { name: rest, range: 'latest' }
  }
  // No semver range has either
  if (spec.includes(':') || spec.includes('/')) throw new Error(`${alias}@${spec}: only registry versions can be installed`)
  return { name: alias, range: spec.trim() || 'latest' }
}

/** compare-versions takes neither `*` nor partial versions (`1`, `1.2`), which npm reads as `1.x`, `1.2.x` */
function normalizeRange(range: string): string | undefined {
  const alternatives = range.split('||').map((part) => {
    if (part.includes(' - ')) return part.trim()
    return part.trim().replace(/([<>=]+)\s+/g, '$1').split(/\s+/).flatMap((comparator) => {
      if (!comparator || /^[*xX]$/.test(comparator)) return []
      if (/^v?\d+$/.test(comparator)) return [`${comparator}.x`]
      if (/^v?\d+\.\d+$/.test(comparator)) return [`${comparator}.x`]
      return [comparator]
    }).join(' ')
  })
  if (alternatives.some(part => !part)) return
  return alternatives.join(' || ')
}

export function matches(version: string, range: string): boolean {
  const normalized = normalizeRange(range)
  if (normalized === undefined) return true
  try {
    return satisfies(version, normalized)
  } catch {
    return false
  }
}

function compare(a: string, b: string): number {
  try {
    return compareVersions(a, b)
  } catch {
    return a.localeCompare(b)
  }
}

/**
 * What npm installs for a range or dist-tag: the `latest` tag when it fits, else the highest version that does,
 * prereleases only for a range naming one. `accept` narrows the choice, e.g. to versions that run on this bot;
 * a range that is just `latest` then falls back to the newest accepted version below it.
 */
export function pickVersion(
  document: Packument,
  range = 'latest',
  accept: (version: PackageVersion) => boolean = () => true,
): PackageVersion | undefined {
  const tags = document['dist-tags'] ?? {}
  if (range !== 'latest' && tags[range] !== undefined) {
    const tagged = document.versions[tags[range]]
    return tagged && accept(tagged) ? tagged : undefined
  }
  const any = range === 'latest' || normalizeRange(range) === undefined
  const latest = tags.latest === undefined ? undefined : document.versions[tags.latest]
  if (latest && accept(latest) && (any || matches(latest.version, range))) return latest
  const prerelease = !any && range.includes('-')
  return Object.values(document.versions)
    .filter(version => (prerelease || !version.version.includes('-'))
      && (any ? !latest || compare(version.version, latest.version) <= 0 : matches(version.version, range))
      && accept(version))
    .sort((a, b) => compare(a.version, b.version))
    .at(-1)
}
