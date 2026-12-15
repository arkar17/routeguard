/**
 * Route identity colours (blue / violet / dark slate). Disjoint from the weather-risk
 * palette (teal, yellow, orange, red, maroon, grey) so selection and risk never collide.
 */
export const ROUTE_COLORS = ['#2563eb', '#7c3aed', '#334155'] as const

export function routeColor(index: number): string {
  return ROUTE_COLORS[index % ROUTE_COLORS.length] ?? '#334155'
}
