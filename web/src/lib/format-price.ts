export function formatPrice(value: string | number | null): string {
  if (value === null) return '—'
  const numeric = Number(value)
  return Number.isFinite(numeric) ? numeric.toFixed(2) : String(value)
}
