const LOCALE = 'en-GB'

export const number = (n: number) =>
  n >= 10_000
    ? new Intl.NumberFormat(LOCALE, { notation: 'compact', maximumFractionDigits: 1 }).format(n)
    : new Intl.NumberFormat(LOCALE).format(n)

export const percent = (n: number) => `${Math.round(n * 100)}%`

export const plural = (n: number, one: string, many = one + 's') => `${number(n)} ${n === 1 ? one : many}`

export const date = (iso: string) =>
  new Intl.DateTimeFormat(LOCALE, { day: 'numeric', month: 'short', year: 'numeric' }).format(new Date(iso))

export const shortDate = (iso: string) =>
  new Intl.DateTimeFormat(LOCALE, { day: 'numeric', month: 'short', timeZone: 'UTC' }).format(new Date(iso))

export function ago(iso: string, now = Date.now()): string {
  const s = Math.round((now - new Date(iso).getTime()) / 1000)
  if (s < 45) return 'just now'
  const format = new Intl.RelativeTimeFormat(LOCALE, { numeric: 'auto' })
  if (s < 3600) return format.format(-Math.max(1, Math.round(s / 60)), 'minute')
  if (s < 86400) return format.format(-Math.round(s / 3600), 'hour')
  if (s < 86400 * 14) return format.format(-Math.round(s / 86400), 'day')
  return date(iso)
}

export function bytes(n: number): string {
  if (n < 1024) return `${n} B`
  if (n < 1024 ** 2) return `${Math.round(n / 1024)} KB`
  return `${(n / 1024 ** 2).toFixed(1)} MB`
}

export const duration = (ms: number) => (ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1)} s`)

const RELATIONS: Record<string, string> = {
  includes: 'includes',
  uses: 'uses',
  requires: 'requires',
  causes: 'causes',
  improves: 'improves',
  reduces: 'reduces',
  created_by: 'was created by',
  works_at: 'works at',
  part_of: 'is part of',
  contrasts_with: 'contrasts with',
  related_to: 'is related to',
  mentions: 'mentions',
}
export const relation = (type: string) => RELATIONS[type] ?? type.replaceAll('_', ' ')

/** How strongly evidence backs a memory, in words. */
export function confidenceLabel(c: number): string {
  if (c >= 0.85) return 'Well supported'
  if (c >= 0.6) return 'Supported'
  if (c >= 0.4) return 'Uncertain'
  return 'Doubtful'
}
