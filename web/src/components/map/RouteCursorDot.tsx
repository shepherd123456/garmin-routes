import { useEffect, useRef } from "react"
import { cn } from "@ui"
import { cursorAfterKey } from "./routeTrack"
import type { RouteCursor } from "./types"

/**
 * The runner's place on the map. It can be reached and moved with the keyboard as well;
 * until then (and without a pointer over the route or the profile) it is not visible.
 */
export function RouteCursorDot({
  cursor,
  color,
}: {
  cursor: RouteCursor
  color: string
}) {
  const ref = useRef<HTMLDivElement | null>(null)
  const latest = useRef(cursor)
  useEffect(() => {
    latest.current = cursor
  })

  // A native listener: the map listens on a parent element, below React's root, and would pan
  // with the same arrow before a React handler could stop the event.
  useEffect(() => {
    const dot = ref.current
    if (!dot) return
    const onKeyDown = (event: KeyboardEvent) => {
      const { at, lengthKm, onChange } = latest.current
      const next = cursorAfterKey(event.key, at, lengthKm)
      if (next === undefined || event.altKey || event.ctrlKey || event.metaKey)
        return
      event.preventDefault()
      event.stopPropagation()
      onChange(next)
    }
    dot.addEventListener("keydown", onKeyDown)
    return () => dot.removeEventListener("keydown", onKeyDown)
  }, [])

  const at = cursor.at ?? 0
  return (
    <div
      ref={ref}
      role="slider"
      tabIndex={0}
      aria-label="Místo na trase v mapě"
      aria-valuemin={0}
      aria-valuemax={Number(cursor.lengthKm.toFixed(1))}
      aria-valuenow={Number((at * cursor.lengthKm).toFixed(1))}
      aria-valuetext={cursor.describe(at)}
      onFocus={() => {
        if (cursor.at === null) cursor.onChange(0)
      }}
      onBlur={() => cursor.onChange(null)}
      className={cn(
        "size-5 rounded-full border-[3px] border-white shadow-[0_0_0_2px_#0f172a,0_2px_6px_rgb(0_0_0/0.5)] outline-none focus-visible:ring-4 focus-visible:ring-ring",
        cursor.at === null && "opacity-0",
      )}
      style={{ backgroundColor: color }}
    />
  )
}
