/**
 * Reserved space for the G5 corridor forecast (0–48 h slider, layer choice, legend and
 * coverage). Controls stay disabled until real corridor data exists: the slider will show
 * weather across the corridor at ONE forecast hour and will never change route risk,
 * which is always weather at each checkpoint's own ETA.
 */
export function ForecastTimeline() {
  return (
    <section
      aria-label="Corridor forecast timeline (not yet available)"
      className="flex flex-wrap items-center gap-x-4 gap-y-1 rounded-lg border border-dashed border-slate-300 bg-white/70 px-3 py-2 text-xs text-muted"
    >
      <span className="font-semibold text-ink">Corridor forecast</span>
      <label htmlFor="forecast-hour" className="sr-only">
        Forecast hour (not yet available)
      </label>
      <input
        id="forecast-hour"
        type="range"
        min={0}
        max={48}
        defaultValue={0}
        disabled
        className="w-40 accent-teal-600 disabled:cursor-not-allowed disabled:opacity-40"
      />
      <span>0–48 h · not yet available</span>
      <span className="basis-full text-[11px] sm:basis-auto">
        Route risk above uses each checkpoint&apos;s own ETA; this corridor view arrives in a later
        release.
      </span>
    </section>
  )
}
