import type { RiskCategory } from '../types/api'

/**
 * Weather-risk palette. Deliberately disjoint from the route identity colours
 * (blue / cyan / slate) so a risk colour is never mistaken for a route. Every use is
 * paired with a text label; colour is never the only signal.
 */
export const RISK_STYLE: Record<RiskCategory, { label: string; color: string; badge: string }> = {
  low: { label: 'Low', color: '#16a34a', badge: 'bg-green-50 text-green-800 ring-green-600/30' },
  moderate: { label: 'Moderate', color: '#eab308', badge: 'bg-yellow-50 text-yellow-800 ring-yellow-600/30' },
  high: { label: 'High', color: '#f97316', badge: 'bg-orange-50 text-orange-800 ring-orange-600/30' },
  severe: { label: 'Severe', color: '#dc2626', badge: 'bg-red-50 text-red-800 ring-red-600/30' },
  no_travel: { label: 'No Travel', color: '#7e22ce', badge: 'bg-purple-50 text-purple-800 ring-purple-600/30' },
  unknown: { label: 'Unknown', color: '#94a3b8', badge: 'bg-slate-100 text-slate-700 ring-slate-400/40' },
}

export const RISK_ORDER: RiskCategory[] = ['low', 'moderate', 'high', 'severe', 'no_travel', 'unknown']

export function riskLabel(level: RiskCategory | null | undefined): string {
  return RISK_STYLE[level ?? 'unknown'].label
}
