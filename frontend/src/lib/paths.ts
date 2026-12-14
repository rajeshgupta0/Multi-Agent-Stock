export function stockPath(exchange: string, symbol: string, tab?: string): string {
  const path = `/stock/${encodeURIComponent(exchange)}/${encodeURIComponent(symbol)}`
  return tab ? `${path}?tab=${encodeURIComponent(tab)}` : path
}
