/** Timestamps are shown in the user's local time zone, with the zone labelled. */
export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return 'Not available'
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return 'Not available'
  // dateStyle/timeStyle cannot be combined with timeZoneName, so list the fields explicitly.
  return new Intl.DateTimeFormat(undefined, {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    timeZoneName: 'short',
  }).format(date)
}

export function formatDate(iso: string | null | undefined): string {
  if (!iso) return 'Not available'
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return 'Not available'
  return new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' }).format(date)
}

export const EXCHANGE_LABEL: Record<string, string> = {
  NSE: 'NSE',
  BSE: 'BSE',
  NYSE: 'NYSE',
  NASDAQ: 'Nasdaq',
}
