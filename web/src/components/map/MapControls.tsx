import type { BasemapId, RouteProfile } from "@/stores/ui"
import { BASEMAP_OPTIONS, getBasemapConfig } from "./basemaps"
import { PROFILE_COLORS, PROFILE_LABELS } from "./types"

interface MapControlsProps {
  basemap: BasemapId
  onBasemapChange: (basemap: BasemapId) => void
  showBasemapSwitcher: boolean
  showLegend: boolean
  visibleProfiles: RouteProfile[]
  hasStart: boolean
}

export function MapControls({
  basemap,
  onBasemapChange,
  showBasemapSwitcher,
  showLegend,
  visibleProfiles,
  hasStart,
}: MapControlsProps) {
  const activeConfig = getBasemapConfig(basemap)

  return (
    <>
      {showBasemapSwitcher && (
        <div
          className="absolute top-2.5 right-2.5 z-10 flex items-center gap-1 rounded-lg border bg-background/90 p-1 shadow-sm backdrop-blur-xs"
          role="group"
          aria-label="Basemap style"
        >
          {BASEMAP_OPTIONS.map((option) => {
            const active = option.id === basemap
            return (
              <button
                key={option.id}
                type="button"
                onClick={() => onBasemapChange(option.id)}
                className={
                  active
                    ? "rounded-md bg-primary px-2 py-1 text-xs font-medium text-primary-foreground"
                    : "rounded-md px-2 py-1 text-xs font-medium text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
                }
              >
                {option.label}
              </button>
            )
          })}
        </div>
      )}

      {showLegend && (
        <div className="pointer-events-none absolute bottom-2.5 left-2.5 z-10 flex flex-wrap items-center gap-3 rounded-lg border bg-background/90 px-2.5 py-1.5 text-xs shadow-sm backdrop-blur-xs">
          {visibleProfiles.map((profile) => (
            <span key={profile} className="inline-flex items-center gap-1.5 font-medium">
              <span
                className="inline-block h-1.5 w-4 rounded-full"
                style={{ backgroundColor: PROFILE_COLORS[profile] }}
              />
              {PROFILE_LABELS[profile]}
            </span>
          ))}
          {hasStart && (
            <span className="inline-flex items-center gap-1.5 font-medium">
              <span className="inline-block size-2.5 rounded-full border border-white bg-rose-600" />
              Start
            </span>
          )}
        </div>
      )}

      <div className="pointer-events-none absolute right-2.5 bottom-1 z-10 hidden max-w-[60%] truncate rounded bg-background/75 px-1.5 py-0.5 text-[10px] text-muted-foreground sm:block">
        {activeConfig.attribution}
      </div>
    </>
  )
}
