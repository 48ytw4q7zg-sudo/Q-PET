/** Shared with the browser-side catalog; no Node dependencies. */
export interface GitHubSource {
  tag: string
  asset: string
  integrity: string
}

export const DEFAULT_GITHUB_MIRRORS = [
  'https://gh-proxy.com/',
  'https://ghfast.top/',
  'https://eo.gh-proxy.cn/github/',
]

export function isGitHubSource(value: unknown): value is GitHubSource {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return false
  const source = value as Record<string, unknown>
  const segment = (value: unknown) => typeof value === 'string' && value.length > 0 && value.length <= 256
    && value === value.trim() && !/[\\/\u0000-\u001f\u007f]/.test(value) && value !== '.' && value !== '..'
  return Object.keys(source).every(key => ['tag', 'asset', 'integrity'].includes(key))
    && segment(source.tag) && segment(source.asset) && /\.(tgz|tar\.gz)$/.test(source.asset as string)
    && typeof source.integrity === 'string' && /^sha512-[A-Za-z0-9+/]{86}==$/.test(source.integrity)
}

export function isGitHubMirror(value: unknown): value is string {
  if (typeof value !== 'string' || value !== value.trim() || /[\s\\]/.test(value)) return false
  try {
    const url = new URL(value)
    return url.protocol === 'https:' && !!url.hostname && !url.username && !url.password && !url.search && !url.hash
  } catch { return false }
}

export function githubAssetUrl(repository: string, source: GitHubSource): string {
  return `${repository}/releases/download/${encodeURIComponent(source.tag)}/${encodeURIComponent(source.asset)}`
}
