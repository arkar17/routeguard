import { useHealth } from '../hooks/useHealth'

export function BackendStatus() {
  const { isPending, isError, refetch, isFetching } = useHealth()

  if (isPending) {
    return (
      <span role="status" className="flex items-center gap-2 text-sm text-slate-300">
        <span className="size-2 animate-pulse rounded-full bg-slate-400" aria-hidden />
        Connecting to API…
      </span>
    )
  }

  if (isError) {
    return (
      <span role="alert" className="flex items-center gap-2 text-sm text-rose-200">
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
    <span role="status" className="flex items-center gap-2 text-sm text-teal-200">
      <span className="size-2 rounded-full bg-teal-400" aria-hidden />
      API connected
    </span>
  )
}
