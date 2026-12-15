/**
 * Route identity colours (blue / cyan / slate). Kept out of the weather-risk palette
 * (green, yellow, orange, red, purple, grey) so route selection and risk never collide.
 */
export const ROUTE_COLORS = ['#1d4ed8', '#0891b2', '#475569'] as const

export function routeColor(index: number): string {
  return ROUTE_COLORS[index % ROUTE_COLORS.length] ?? '#475569'
}
