import type { RiskCategory } from '../types/api'

/**
 * Weather-risk palette (design tokens in index.css). `color` fills map features and
 * bars; `ink` is a darker variant for text on white. Every use is paired with a text
 * label, so colour is never the only signal.
 */
export const RISK_STYLE: Record<RiskCategory, { label: string; color: string; ink: string; tint: string }> = {
  low: { label: 'Low', color: '#168477', ink: '#0f6158', tint: '#e7f4f2' },
  moderate: { label: 'Moderate', color: '#e0c34d', ink: '#6b5410', tint: '#fbf5dc' },
  high: { label: 'High', color: '#e99636', ink: '#8a4a07', tint: '#fdf0e1' },
  severe: { label: 'Severe', color: '#cb494d', ink: '#a3282d', tint: '#faeaea' },
  no_travel: { label: 'No Travel', color: '#80334d', ink: '#80334d', tint: '#f4e8ec' },
  unknown: { label: 'Unknown', color: '#8d99a4', ink: '#4b5763', tint: '#eef1f3' },
}

export const RISK_ORDER: RiskCategory[] = ['low', 'moderate', 'high', 'severe', 'no_travel', 'unknown']

export function riskLabel(level: RiskCategory | null | undefined): string {
  return RISK_STYLE[level ?? 'unknown'].label
}
