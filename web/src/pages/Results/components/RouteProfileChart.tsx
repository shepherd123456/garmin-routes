import { num } from "@kit"
import { cn } from "@ui"
import { useId, useMemo, type KeyboardEvent, type PointerEvent } from "react"
import {
  cursorAfterKey,
  PROFILE_COLORS,
  type RouteCursor,
} from "@/components/map"
import { RESULTS_COPY } from "../copy"
import {
  heightAt,
  heightScale,
  kmTicks,
  linePoints,
  unpavedAt,
  type RouteProperties,
} from "../profile"

// Paved is the neutral ground, unpaved the earth on it: apart for colour-blind readers too, each
// with its own step for the dark page (checked with the palette validator of the dataviz skill).
const SURFACE_CLASS = {
  paved: "bg-[#64748b] dark:bg-[#7f93ad]",
  unpaved: "bg-[#b45309] dark:bg-[#c77a2c]",
}

const percent = (share: number) => `${share * 100}%`

/**
 * The height along the selected route with its surface under it. web-kit's LineChart has neither
 * a fill nor a cursor that can be read and set from outside, which the link with the map needs.
 */
export function RouteProfileChart({
  route,
  cursor,
}: {
  route: RouteProperties
  cursor: RouteCursor
}) {
  const copy = RESULTS_COPY.profile
  const fillId = useId()
  const color = PROFILE_COLORS[route.profile]
  const length = route.length_km
  const heights = route.elevation?.heights_m
  const steepest = route.elevation?.steepest
  const surfaces = route.surfaces ?? []

  const drawing = useMemo(() => {
    if (!heights) return null
    const scale = heightScale(heights)
    const line = `M${linePoints(heights, scale).join("L")}`
    let steep: { line: string; middle: number; top: number } | null = null
    if (steepest) {
      const [from, to] = [
        steepest.from_km / length,
        Math.min(1, steepest.to_km / length),
      ]
      const middle = (from + to) / 2
      const top = Math.max(heightAt(heights, from), heightAt(heights, to))
      steep = {
        line: `M${linePoints(heights, scale, from, to).join("L")}`,
        middle,
        top: (scale.high - top) / (scale.high - scale.low),
      }
    }
    return { scale, line, steep }
  }, [heights, steepest, length])

  const at = cursor.at
  const unpaved = at === null ? null : unpavedAt(route, at)

  const point = (event: PointerEvent<HTMLDivElement>) => {
    const box = event.currentTarget.getBoundingClientRect()
    if (box.width <= 0) return
    const share = Math.min(
      1,
      Math.max(0, (event.clientX - box.left) / box.width),
    )
    cursor.onChange(Math.round(share * 1000) / 1000)
  }
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.altKey || event.ctrlKey || event.metaKey) return
    const next = cursorAfterKey(event.key, at, length)
    if (next === undefined) return
    event.preventDefault()
    cursor.onChange(next)
  }

  return (
    <section
      aria-label={heights ? copy.label : copy.surfaceLabel}
      className={heights ? "pt-2" : "pt-8"}
    >
      {heights && route.ascent_m != null ? (
        // The place under the pointer is written over this line.
        <p className={cn("mb-1 flex flex-wrap gap-x-4 text-sm", at !== null && "invisible")}>
          <span className="font-medium">
            {copy.climb(num(route.ascent_m, 0), num(route.descent_m, 0))}
          </span>
          {steepest ? (
            <span className="text-muted-foreground">
              {copy.steepest(
                num(steepest.grade_pct, 0),
                num(steepest.from_km),
                num(steepest.to_km),
              )}
            </span>
          ) : null}
        </p>
      ) : null}

      <div className={cn(drawing && "pl-12")}>
        <div
          role="slider"
          tabIndex={0}
          aria-label={copy.slider}
          aria-valuemin={0}
          aria-valuemax={Number(length.toFixed(1))}
          aria-valuenow={Number(((at ?? 0) * length).toFixed(1))}
          aria-valuetext={cursor.describe(at ?? 0)}
          onFocus={(event) => {
            // A pointer sets its own place; the keyboard begins at the start.
            if (at === null && event.currentTarget.matches(":focus-visible"))
              cursor.onChange(0)
          }}
          onBlur={() => cursor.onChange(null)}
          onKeyDown={onKeyDown}
          onPointerDown={point}
          onPointerMove={point}
          onPointerLeave={(event) => {
            // A lifted finger leaves too, but the runner now wants to look at the map.
            if (event.pointerType === "mouse") cursor.onChange(null)
          }}
          className="relative cursor-crosshair touch-pan-y rounded-sm outline-none select-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-card"
        >
          {drawing && heights ? (
            <div className="relative h-28 sm:h-32" data-testid="height-plot">
              {drawing.scale.ticks.map((tick) => (
                <div
                  key={tick}
                  className="absolute inset-x-0 border-t"
                  style={{
                    top: percent(
                      (drawing.scale.high - tick) /
                        (drawing.scale.high - drawing.scale.low),
                    ),
                  }}
                >
                  <span className="absolute right-full mr-1.5 -translate-y-1/2 text-[11px] whitespace-nowrap text-muted-foreground tabular-nums">
                    {num(tick, 0)} m
                  </span>
                </div>
              ))}
              <svg
                viewBox="0 0 1000 100"
                preserveAspectRatio="none"
                aria-hidden="true"
                className="absolute inset-0 size-full overflow-visible"
              >
                <defs>
                  <linearGradient id={fillId} x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor={color} stopOpacity={0.35} />
                    <stop offset="100%" stopColor={color} stopOpacity={0.06} />
                  </linearGradient>
                </defs>
                <path
                  d={`${drawing.line}L1000 100L0 100Z`}
                  fill={`url(#${fillId})`}
                />
                <path
                  d={drawing.line}
                  fill="none"
                  stroke={color}
                  strokeWidth={2}
                  strokeLinejoin="round"
                  strokeLinecap="round"
                  vectorEffect="non-scaling-stroke"
                />
                {drawing.steep ? (
                  <path
                    d={drawing.steep.line}
                    fill="none"
                    stroke="currentColor"
                    strokeWidth={4}
                    strokeLinejoin="round"
                    strokeLinecap="round"
                    vectorEffect="non-scaling-stroke"
                  />
                ) : null}
              </svg>
              {drawing.steep && steepest && at === null ? (
                <span
                  className="absolute -translate-y-full px-1.5 text-xs font-semibold whitespace-nowrap"
                  style={{
                    left: percent(drawing.steep.middle),
                    top: percent(drawing.steep.top),
                    // To the left of a way up the line is lower, so the label lies free there.
                    transform: drawing.steep.middle > 0.1 ? "translateX(-100%)" : undefined,
                  }}
                >
                  {num(steepest.grade_pct, 0)} %
                </span>
              ) : null}
            </div>
          ) : null}

          {surfaces.length > 0 ? (
            <div
              className={cn(
                "relative h-2 overflow-hidden rounded-full",
                drawing && "mt-1",
              )}
              data-testid="surface-strip"
            >
              {surfaces.map((part) => (
                <span
                  key={part.from_km}
                  className={cn(
                    "absolute inset-y-0",
                    SURFACE_CLASS[part.unpaved ? "unpaved" : "paved"],
                    part.from_km > 0 && "border-l-2 border-card",
                  )}
                  style={{
                    left: percent(part.from_km / length),
                    width: percent((part.to_km - part.from_km) / length),
                  }}
                />
              ))}
            </div>
          ) : null}

          {at !== null ? (
            <div
              className="pointer-events-none absolute inset-0"
              aria-hidden="true"
            >
              <div
                className="absolute inset-y-0 w-px -translate-x-1/2 bg-foreground/70"
                style={{ left: percent(at) }}
              />
              {drawing && heights ? (
                <div className="absolute inset-x-0 top-0 h-28 sm:h-32">
                  <span
                    className="absolute size-3 -translate-1/2 rounded-full border-2 border-card"
                    style={{
                      backgroundColor: color,
                      left: percent(at),
                      top: percent(
                        (drawing.scale.high - heightAt(heights, at)) /
                          (drawing.scale.high - drawing.scale.low),
                      ),
                    }}
                  />
                </div>
              ) : null}
              <div
                className="absolute bottom-full mb-1 flex items-center gap-2 rounded-md border bg-popover px-2 py-1 text-xs whitespace-nowrap text-popover-foreground shadow-md"
                style={{
                  left: percent(at),
                  transform: `translateX(-${at * 100}%)`,
                }}
              >
                <span className="font-semibold tabular-nums">
                  {num(at * length)} km
                </span>
                {heights ? (
                  <span className="tabular-nums">
                    {copy.height(num(heightAt(heights, at), 0))}
                  </span>
                ) : null}
                {unpaved !== null ? (
                  <span className="flex items-center gap-1 text-muted-foreground">
                    <SurfaceKey unpaved={unpaved} />
                    {unpaved ? copy.unpaved : copy.paved}
                  </span>
                ) : null}
              </div>
            </div>
          ) : null}
        </div>

        <div
          className="relative mt-1 h-4 text-[11px] text-muted-foreground tabular-nums"
          aria-hidden="true"
        >
          {kmTicks(length).map((km) => (
            <span
              key={km}
              className={cn("absolute", km > 0 && "-translate-x-1/2")}
              style={{ left: percent(km / length) }}
            >
              {num(km, km % 1 ? 1 : 0)}
            </span>
          ))}
          <span className="absolute right-0">km</span>
        </div>
      </div>

      {surfaces.length > 0 ? (
        <ul className="mt-1 flex flex-wrap gap-x-4 text-xs text-muted-foreground">
          {[false, true]
            .filter((kind) => surfaces.some((part) => part.unpaved === kind))
            .map((kind) => (
              <li key={String(kind)} className="flex items-center gap-1.5">
                <SurfaceKey unpaved={kind} />
                {kind ? copy.unpaved : copy.paved}{" "}
                {num(
                  ((kind ? route.unpaved_pct : 100 - route.unpaved_pct) / 100) *
                    length,
                )}{" "}
                km
              </li>
            ))}
        </ul>
      ) : null}
      <p className="mt-1 text-[11px] text-muted-foreground">
        {[
          heights && copy.heightSource,
          surfaces.length > 0 && copy.surfaceSource,
        ]
          .filter(Boolean)
          .join(" ")}
      </p>
    </section>
  )
}

function SurfaceKey({ unpaved }: { unpaved: boolean }) {
  return (
    <span
      className={cn(
        "inline-block size-2 rounded-xs",
        SURFACE_CLASS[unpaved ? "unpaved" : "paved"],
      )}
      aria-hidden="true"
    />
  )
}
