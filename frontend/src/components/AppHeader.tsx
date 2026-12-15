import { BackendStatus } from './BackendStatus'

export type AppMode = 'live' | 'demo'

interface AppHeaderProps {
  mode: AppMode
  onModeChange: (mode: AppMode) => void
}

/** Original geometric mark: a shield outline with a route line through it. */
function Logo() {
  return (
    <svg viewBox="0 0 32 32" className="size-7 shrink-0" aria-hidden>
      <path d="M16 2.5 27 6.5v8.6c0 7-4.6 12.4-11 14.4C9.6 27.5 5 22.1 5 15.1V6.5Z" fill="#183649" stroke="#2fb5a4" strokeWidth="1.6" />
      <path d="M10.5 21.5c2.8-1 3-4.2 5.5-5s4.2-2.4 5.5-6" fill="none" stroke="#fff" strokeWidth="2" strokeLinecap="round" />
      <circle cx="10.5" cy="21.5" r="1.9" fill="#2fb5a4" />
      <circle cx="21.5" cy="10.5" r="1.9" fill="#2fb5a4" />
    </svg>
  )
}

export function AppHeader({ mode, onModeChange }: AppHeaderProps) {
  return (
    <header className="flex h-14 shrink-0 items-center justify-between gap-3 bg-navy-900 px-3 text-white sm:px-5">
      <div className="flex min-w-0 items-center gap-2.5">
        <Logo />
        <div className="min-w-0 leading-tight">
          <h1 className="text-[15px] font-semibold tracking-tight">RouteGuard</h1>
          <p className="hidden truncate text-[11px] text-slate-300 md:block">
            Weather-aware truck route planning
          </p>
        </div>
      </div>
      <div className="flex items-center gap-3">
        <div role="radiogroup" aria-label="Data mode" className="flex rounded-md bg-navy-950/60 p-0.5 text-xs">
          {(
            [
              ['live', 'Live planning', 'Live'],
              ['demo', 'Demo scenario', 'Demo'],
            ] as const
          ).map(([value, label, short]) => (
            <button
              key={value}
              type="button"
              role="radio"
              aria-checked={mode === value}
              aria-label={label}
              onClick={() => onModeChange(value)}
              className={`min-h-8 rounded px-2.5 font-medium transition-colors sm:px-3 ${
                mode === value
                  ? value === 'demo'
                    ? 'bg-amber-300 text-navy-950'
                    : 'bg-white text-navy-900'
                  : 'text-slate-300 hover:text-white'
              }`}
            >
              <span className="sm:hidden">{short}</span>
              <span className="hidden sm:inline">{label}</span>
            </button>
          ))}
        </div>
        <BackendStatus />
      </div>
    </header>
  )
}
