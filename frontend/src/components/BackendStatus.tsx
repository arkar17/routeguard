import { useHealth } from '../hooks/useHealth'

export function BackendStatus() {
  const { isPending, isError, refetch, isFetching } = useHealth()

  if (isPending) {
    return (
      <span role="status" className="flex items-center gap-2 text-xs text-slate-300">
        <span className="size-2 animate-pulse rounded-full bg-slate-400" aria-hidden />
        <span className="hidden lg:inline">Connecting…</span>
      </span>
    )
  }

  if (isError) {
    return (
      <span role="alert" className="flex items-center gap-2 text-xs text-rose-200">
        <span className="size-2 rounded-full bg-rose-400" aria-hidden />
        API unavailable
        <button
          type="button"
          onClick={() => void refetch()}
          disabled={isFetching}
          className="rounded border border-rose-300/40 px-2 py-0.5 text-xs hover:bg-rose-400/10 disabled:opacity-50"
        >
          {isFetching ? 'Retrying…' : 'Retry'}
        </button>
      </span>
    )
  }

  return (
    <span role="status" className="flex items-center gap-2 text-xs text-slate-300" title="RouteGuard API reachable">
      <span className="size-2 rounded-full bg-teal-400" aria-hidden />
      <span className="sr-only lg:not-sr-only">API online</span>
    </span>
  )
}
