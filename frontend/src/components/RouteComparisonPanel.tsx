import { Panel, PlaceholderNote } from './Panel'

export function RouteComparisonPanel() {
  return (
    <Panel
      title="Route comparison"
      subtitle="Up to three truck routes, ranked by weather risk at each checkpoint's ETA"
    >
      <PlaceholderNote>No trip planned yet. Routes, risk miles and the recommendation will appear here.</PlaceholderNote>
    </Panel>
  )
}
