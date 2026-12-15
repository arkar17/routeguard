import type { ReactNode } from 'react'

interface PanelProps {
  title: string
  subtitle?: string
  children: ReactNode
  className?: string
}

export function Panel({ title, subtitle, children, className = '' }: PanelProps) {
  return (
    <section
      aria-label={title}
      className={`rounded-lg border border-slate-200 bg-white p-4 shadow-sm ${className}`}
    >
      <header className="mb-3">
        <h2 className="text-sm font-semibold text-navy-900">{title}</h2>
        {subtitle && <p className="mt-0.5 text-xs text-slate-500">{subtitle}</p>}
      </header>
      {children}
    </section>
  )
}

export function PlaceholderNote({ children }: { children: ReactNode }) {
  return (
    <p className="rounded-md border border-dashed border-slate-300 bg-slate-50 px-3 py-2 text-xs text-slate-500">
      {children}
    </p>
  )
}
