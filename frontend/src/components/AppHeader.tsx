import { BackendStatus } from './BackendStatus'

export function AppHeader() {
  return (
    <header className="flex h-14 shrink-0 items-center justify-between bg-navy-900 px-4 text-white shadow-md sm:px-6">
      <div className="flex items-center gap-3">
        <img src="/favicon.svg" alt="" className="size-7" />
        <div className="leading-tight">
          <h1 className="text-base font-semibold tracking-tight">RouteGuard</h1>
          <p className="hidden text-xs text-slate-300 sm:block">Weather-aware truck routing</p>
        </div>
      </div>
      <BackendStatus />
    </header>
  )
}
