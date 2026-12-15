import type { CorridorCell } from '../types/api'
import { RISK_ORDER, RISK_STYLE } from './riskStyle'

export type CorridorLayer = 'risk' | 'wind' | 'rain' | 'snow'

export const CORRIDOR_LAYERS: { id: CorridorLayer; label: string; short: string }[] = [
  { id: 'risk', label: 'Combined weather risk', short: 'Risk' },
  { id: 'wind', label: 'Sustained wind', short: 'Wind' },
  { id: 'rain', label: 'Rainfall', short: 'Rain' },
  { id: 'snow', label: 'Snowfall', short: 'Snow' },
]

export const UNAVAILABLE_COLOR = RISK_STYLE.unknown.color

interface Bin {
  /** Inclusive lower bound in the layer's unit. */
  min: number
  color: string
  label: string
}

/**
 * Fixed scales anchored on the assessment thresholds (never rescaled per hour, so the
 * same weather always has the same colour). Hues differ from the risk palette.
 */
const SCALES: Record<Exclude<CorridorLayer, 'risk'>, { unit: string; bins: Bin[] }> = {
  wind: {
    unit: 'mph',
    bins: [
      { min: 0, color: '#d3e7f0', label: '< 15' },
      { min: 15, color: '#a9d3e6', label: '15–25' },
      { min: 25, color: '#5ba4cf', label: '25–35' },
      { min: 35, color: '#2c6fb0', label: '35–45' },
      { min: 45, color: '#2a3f8f', label: '45–55' },
      { min: 55, color: '#1b1550', label: '≥ 55' },
    ],
  },
  rain: {
    unit: 'in/h',
    bins: [
      { min: 0, color: '#d9ebe2', label: 'None' },
      { min: 0.005, color: '#b7e1cd', label: '< 0.10' },
      { min: 0.1, color: '#5fbf9f', label: '0.10–0.25' },
      { min: 0.25, color: '#1f8f83', label: '0.25–0.50' },
      { min: 0.5, color: '#105f6e', label: '0.50–1.00' },
      { min: 1.0001, color: '#06304a', label: '> 1.00' },
    ],
  },
  snow: {
    unit: 'in/h',
    bins: [
      { min: 0, color: '#e2dcec', label: 'None' },
      { min: 0.005, color: '#d8cdeb', label: '< 0.5' },
      { min: 0.5, color: '#b19ad6', label: '0.5–1.0' },
      { min: 1, color: '#8462bd', label: '1.0–2.0' },
      { min: 2, color: '#5b3596', label: '2.0–3.0' },
      { min: 3.0001, color: '#330f62', label: '> 3.0' },
    ],
  },
}

/** Value shown for one cell at one hour; null = unavailable (Unknown for risk). */
export function cellValue(cell: CorridorCell, layer: CorridorLayer, hour: number): number | null {
  switch (layer) {
    case 'risk':
      return cell.risk[hour] ?? null
    case 'wind':
      return cell.wind_mph[hour] ?? null
    case 'rain':
      return cell.rain_in_per_hour[hour] ?? null
    case 'snow':
      return cell.snow_in_per_hour[hour] ?? null
  }
}

export function cellColor(layer: CorridorLayer, value: number | null): string {
  if (value === null) return UNAVAILABLE_COLOR
  if (layer === 'risk') return RISK_STYLE[RISK_ORDER[value] ?? 'unknown'].color
  const bins = SCALES[layer].bins
  let color = bins[0]!.color
  for (const b of bins) if (value >= b.min) color = b.color
  return color
}

export interface LegendItem {
  color: string
  label: string
  unavailable?: boolean
}

export function legendFor(layer: CorridorLayer): { unit: string | null; items: LegendItem[] } {
  if (layer === 'risk') {
    return {
      unit: null,
      items: RISK_ORDER.map((c) => ({
        color: RISK_STYLE[c].color,
        label: c === 'unknown' ? 'Unknown (no data)' : RISK_STYLE[c].label,
        unavailable: c === 'unknown',
      })),
    }
  }
  const { unit, bins } = SCALES[layer]
  return {
    unit,
    items: [
      ...bins.map((b) => ({ color: b.color, label: b.label })),
      { color: UNAVAILABLE_COLOR, label: 'Unavailable', unavailable: true },
    ],
  }
}

export function formatLayerValue(layer: CorridorLayer, value: number | null): string {
  if (value === null) return 'Unavailable'
  if (layer === 'risk') return RISK_STYLE[RISK_ORDER[value] ?? 'unknown'].label
  if (layer === 'wind') return `${value.toFixed(0)} mph`
  return `${value.toFixed(2)} in/h`
}
