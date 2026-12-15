/** Distinct, colour-blind-friendly route colours (teal / indigo / amber). */
export const ROUTE_COLORS = ['#0d9488', '#4f46e5', '#d97706'] as const

export function routeColor(index: number): string {
  return ROUTE_COLORS[index % ROUTE_COLORS.length] ?? '#475569'
}
