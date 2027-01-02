import { PROFILE_COLORS } from "@/components/map"
import type { RouteFeature } from "@/lib/api"
import { RESULTS_COPY } from "../copy"

/** A few sentences about the selected route, written by the server from measured facts. */
export function RouteStory({ route }: { route: RouteFeature | null }) {
  const story = route?.properties.story
  if (!route || !story) return null
  return (
    <section
      aria-labelledby="route-story-title"
      className="rounded-xl border bg-card p-5"
      style={{
        borderLeft: `4px solid ${PROFILE_COLORS[route.properties.profile]}`,
      }}
    >
      <h2
        id="route-story-title"
        className="text-sm font-medium text-muted-foreground"
      >
        {RESULTS_COPY.story.title}
      </h2>
      <p className="mt-2 text-lg leading-relaxed text-pretty">{story}</p>
    </section>
  )
}
