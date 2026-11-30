import Schema from 'schemastery'
import type { BuiltinConfig } from '../../../host'
import { MARKET_PACKAGE } from './catalog'
import { isPackageName } from './registry'
import { DEFAULT_GITHUB_MIRRORS, isGitHubMirror } from './github-source'

export interface MarketSettings {
  registry: string
  mirrors: string[]
  catalog: string
  githubMirrors?: string[]
}

export const MarketSchema: Schema<MarketSettings> = Schema.object({
  registry: Schema.string().role('link').default('https://registry.npmjs.org')
    .description('主源：查插件目录、检查更新时先问它，一般用 npm 官方源 https://registry.npmjs.org。连不上时改问镜像源，用版本最新的那个'),
  mirrors: Schema.array(Schema.string().role('link')).default([
    'https://registry.npmmirror.com',
    'https://mirrors.huaweicloud.com/repository/npm',
    'https://mirrors.cloud.tencent.com/npm',
  ]).description('镜像源：下载插件和依赖时按顺序先用它们，哪个有需要的版本就用哪个，都没有再用主源'),
  catalog: Schema.string().default(MARKET_PACKAGE)
    .description('提供插件列表和已审核版本的 npm 目录包，不清楚时保持默认即可'),
  githubMirrors: Schema.array(Schema.string().role('link')).default(DEFAULT_GITHUB_MIRRORS)
    .description('GitHub 下载镜像前缀，按顺序尝试，最后直连 GitHub。支持 /github/ 等路径；留空仅直连'),
})

/** Every registry to use: the main one first, then the mirrors (Registries orders them per lookup) */
export const registriesOf = (settings: MarketSettings): string[] => [settings.registry, ...(settings.mirrors ?? [])]

const sameUrl = (a: string, b: string) => a.replace(/\/+$/, '') === b.replace(/\/+$/, '')

const isWebUrl = (value: string) => {
  try {
    const url = new URL(value)
    return ['https:', 'http:'].includes(url.protocol) && !!url.hostname
  } catch {
    return false
  }
}

export const marketSettings: BuiltinConfig<MarketSettings> = {
  normalize(value) {
    const registry = value.registry?.trim()
    // Absent stays absent, so the default mirrors apply
    let mirrors: string[] | undefined
    if (Array.isArray(value.mirrors)) {
      mirrors = []
      // Blank rows the form leaves behind, repeats and the main registry itself add nothing; the schema then
      // rejects anything that is no string
      for (const raw of value.mirrors as unknown[]) {
        const mirror = typeof raw === 'string' ? raw.trim() : raw
        if (mirror === '') continue
        if (typeof mirror === 'string' && ((registry && sameUrl(mirror, registry)) || mirrors.some(other => sameUrl(other, mirror)))) continue
        mirrors.push(mirror as string)
      }
    }
    const githubMirrors = Array.isArray(value.githubMirrors)
      ? [...new Set(value.githubMirrors.map(raw => typeof raw === 'string' ? raw.trim().replace(/\/+$/, '') + '/' : raw).filter(raw => raw !== '/'))]
      : undefined
    return { registry, mirrors, catalog: value.catalog?.trim(), ...(githubMirrors === undefined ? {} : { githubMirrors }) } as MarketSettings
  },
  check(value) {
    const issues: { path: string[]; message: string }[] = []
    if (!isWebUrl(value.registry)) issues.push({ path: ['registry'], message: '要填 http:// 或 https:// 开头的有效地址' })
    for (const [index, mirror] of (value.mirrors ?? []).entries()) {
      if (!isWebUrl(mirror)) issues.push({ path: ['mirrors', String(index)], message: '要填 http:// 或 https:// 开头的有效地址' })
    }
    if (!isPackageName(value.catalog)) issues.push({ path: ['catalog'], message: '要填有效的 npm 包名，不能包含版本、URL 或文件路径' })
    for (const [index, mirror] of (value.githubMirrors ?? []).entries()) {
      if (!isGitHubMirror(mirror)) issues.push({ path: ['githubMirrors', String(index)], message: '要填不含凭据、查询参数和片段的 HTTPS 镜像前缀，可包含路径' })
    }
    return issues
  },
}
