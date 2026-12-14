import { Info } from "lucide-react"
import { useEffect, useRef, useState } from "react"
import type { BasemapId, RouteProfile } from "@/stores/ui"
import { useCartoKey } from "@/lib/queries"
import { basemapOptions, getBasemapConfig } from "./basemaps"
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
  const cartoKey = useCartoKey()
  const activeConfig = getBasemapConfig(basemap, cartoKey)
  const [infoOpen, setInfoOpen] = useState(false)
  const switcherContainerRef = useRef<HTMLDivElement | null>(null)

  useEffect(() => {
    if (!infoOpen) return
    const handlePointerDown = (event: PointerEvent) => {
      if (
        switcherContainerRef.current &&
        !switcherContainerRef.current.contains(event.target as Node)
      ) {
        setInfoOpen(false)
      }
    }
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setInfoOpen(false)
      }
    }
    document.addEventListener("pointerdown", handlePointerDown)
    document.addEventListener("keydown", handleKeyDown)
    return () => {
      document.removeEventListener("pointerdown", handlePointerDown)
      document.removeEventListener("keydown", handleKeyDown)
    }
  }, [infoOpen])

  return (
    <>
      {showBasemapSwitcher && (
        <div
          ref={switcherContainerRef}
          className="absolute top-2.5 right-2.5 z-10 flex flex-col items-end gap-1.5"
        >
          <div
            className="flex items-center gap-1 rounded-lg border bg-background/90 p-1 shadow-sm backdrop-blur-xs"
            role="group"
            aria-label="Podkladová mapa"
          >
            {basemapOptions(cartoKey).map((option) => {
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

          <button
            type="button"
            aria-expanded={infoOpen}
            onClick={() => setInfoOpen((prev) => !prev)}
            className="inline-flex items-center gap-1 rounded-md border bg-background/90 px-2 py-1 text-[11px] font-medium text-muted-foreground shadow-sm backdrop-blur-xs transition-colors hover:bg-muted hover:text-foreground"
          >
            <Info className="size-3" aria-hidden="true" />
            <span>K čemu jsou podkladové mapy?</span>
          </button>

          {infoOpen && (
            <div
              role="dialog"
              aria-label="K čemu jsou podkladové mapy?"
              className="w-72 max-w-[calc(100vw-3rem)] rounded-lg border bg-background/95 p-3 text-xs leading-relaxed text-foreground shadow-md backdrop-blur-xs"
            >
              Mapa: běžná mapa s ulicemi a názvy, nejlepší na orientaci. Topo: turistická mapa s
              vrstevnicemi, lesy a stezkami, hodí se na terén a trasy mimo silnici. Satelit: letecké
              snímky, uvidíš, kde je stín, pole nebo zástavba. Trasa je na všech stejná, mění se jen
              podklad.
            </div>
          )}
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
