/** Number of hourly forecast frames shown by the timeline (0–48 h inclusive). */
export const FORECAST_FRAME_COUNT = 49

/** Label for a forecast offset relative to departure, e.g. "+6 h". */
export function formatForecastOffset(hours: number): string {
  return hours === 0 ? 'Departure' : `+${hours} h`
}
