import type { ReactNode } from 'react'

interface PanelProps {
  title: string
  subtitle?: string
  actions?: ReactNode
  children: ReactNode
  className?: string
  id?: string
}

export function Panel({ title, subtitle, actions, children, className = '', id }: PanelProps) {
  return (
    <section
      id={id}
      aria-label={title}
      className={`rounded-lg border border-line bg-white p-4 shadow-xs ${className}`}
    >
      <header className="mb-3 flex items-start justify-between gap-2">
        <div>
          <h2 className="text-sm font-semibold text-navy-900">{title}</h2>
          {subtitle && <p className="mt-0.5 text-xs text-muted">{subtitle}</p>}
        </div>
        {actions}
      </header>
      {children}
    </section>
  )
}

export function PlaceholderNote({ children }: { children: ReactNode }) {
  return (
    <p className="rounded-md border border-dashed border-slate-300 bg-slate-50 px-3 py-2 text-xs text-muted">
      {children}
    </p>
  )
}
