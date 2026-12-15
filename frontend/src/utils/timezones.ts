/** US zones offered when the origin zone must be chosen or overridden explicitly. */
export const US_TIMEZONES = [
  'America/New_York',
  'America/Chicago',
  'America/Denver',
  'America/Phoenix',
  'America/Los_Angeles',
  'America/Anchorage',
  'Pacific/Honolulu',
] as const

/** Tomorrow's date (YYYY-MM-DD) in the given zone, for the default departure. */
export function tomorrowInZone(timeZone: string): string {
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).format(new Date(Date.now() + 24 * 3600 * 1000))
  return parts // en-CA formats as YYYY-MM-DD
}
