import { mkdtemp, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { readLocalPackage } from './archive'
import type { CatalogEntry } from './catalog'
import { DEFAULT_GITHUB_MIRRORS, githubAssetUrl, isGitHubMirror } from './github-source'
import type { PackageSource } from './installer'
import { IntegrityError, Registry, RegistryError, type Fetch, type PackageVersion, type RegistryClient } from './registry'

const MAX_DOWNLOAD = 256 * 1024 * 1024
export const canFallbackToGitHub = (error: unknown) => error instanceof RegistryError && !(error instanceof IntegrityError)
  && (error.status === undefined || [404, 408, 429].includes(error.status) || error.status >= 500)

/** Resolve the actual archive before dependency planning, even when npm metadata exists but its file is unavailable. */
export class GitHubPackages {
  private pending = new Map<string, Promise<PackageSource>>()
  private cache?: { key: string; expires: number; source: PackageSource }
  private downloader: Registry
  private mirrors: string[]

  constructor(mirrors: readonly string[] = DEFAULT_GITHUB_MIRRORS, fetch: Fetch = (url, init) => globalThis.fetch(url, init)) {
    if (!mirrors.every(isGitHubMirror)) throw new Error('GitHub 镜像必须是无凭据、查询参数和片段的 HTTPS 前缀')
    this.mirrors = [...new Set(mirrors.map(url => url.replace(/\/+$/, '') + '/'))]
    this.downloader = new Registry('https://github.com', async (url, init) => {
      // Bound connection/header latency separately from the time allowed to transfer a native bundle.
      const controller = new AbortController()
      const timer = setTimeout(() => controller.abort(new Error('GitHub 下载连接超时')), 15_000)
      try {
        return await fetch(url, { ...init, credentials: 'omit', headers: { Accept: 'application/octet-stream' },
          signal: init?.signal ? AbortSignal.any([init.signal, controller.signal]) : controller.signal })
      } finally { clearTimeout(timer) }
    })
  }

  resolve(entry: CatalogEntry, registry: RegistryClient, npm?: PackageVersion): Promise<PackageSource> {
    const key = JSON.stringify([entry.name, entry.version, entry.repository, entry.github, npm?.dist])
    if (this.cache?.key === key && this.cache.expires > Date.now()) return Promise.resolve(this.cache.source)
    const pending = this.pending.get(key)
    if (pending) return pending
    const result = this.read(entry, registry, npm).then(source => {
      // Keep only one small archive; large native bundles are held only by the active operation.
      if (source.directory === undefined && source.tarball && source.tarball.length <= 32 * 1024 * 1024) {
        this.cache = { key, expires: Date.now() + 60_000, source }
      }
      return source
    }).finally(() => this.pending.delete(key))
    this.pending.set(key, result)
    return result
  }

  private async read(entry: CatalogEntry, registry: RegistryClient, npm?: PackageVersion): Promise<PackageSource> {
    const errors: string[] = []
    if (npm) {
      try {
        const data = await registry.tarball(npm, MAX_DOWNLOAD)
        return await this.inspect(entry, npm, data)
      } catch (error) {
        if (!canFallbackToGitHub(error)) throw error
        errors.push((error as Error).message)
      }
    }
    if (!entry.github) throw new RegistryError('缺少 GitHub 安装来源')
    const official = githubAssetUrl(entry.repository, entry.github)
    const version: PackageVersion = { name: entry.name, version: entry.version,
      dist: { tarball: official, integrity: entry.github.integrity } }
    for (const url of [...this.mirrors.map(prefix => prefix + official), official]) {
      let data: Buffer
      try {
        data = await this.downloader.tarball({ ...version, dist: { ...version.dist, tarball: url } }, MAX_DOWNLOAD)
      } catch (error) {
        if (!canFallbackToGitHub(error)) throw error
        errors.push((error as Error).message)
        continue
      }
      return this.inspect(entry, version, data)
    }
    throw new RegistryError(`${entry.name}@${entry.version}: npm 和 GitHub 下载均不可用：${errors.join('; ')}`)
  }

  private async inspect(entry: CatalogEntry, version: PackageVersion, data: Buffer): Promise<PackageSource> {
    const directory = await mkdtemp(path.join(tmpdir(), 'luckylillia-github-'))
    try {
      const archive = path.join(directory, 'plugin.tgz')
      await writeFile(archive, data)
      const source = await readLocalPackage(archive, 'plugin.tgz', path.join(directory, 'package'), { maxBytes: 1024 * 1024 * 1024, maxEntries: 100_000 })
      if (source.manifest.name !== entry.name || source.manifest.version !== entry.version) {
        throw new IntegrityError(`安装包内的包名或版本与市场目录不一致：${entry.name}@${entry.version}`)
      }
      return { manifest: { ...source.manifest, dist: version.dist }, tarball: data }
    } finally {
      await rm(directory, { recursive: true, force: true })
    }
  }
}
