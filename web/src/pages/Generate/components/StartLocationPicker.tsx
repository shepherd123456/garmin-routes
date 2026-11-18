import { MapPin, Search } from "lucide-react"
import { MapView } from "@/components/map"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { useStartSearch } from "../hooks/useStartSearch"
import type { StartPointValue } from "../schema"

interface StartLocationPickerProps {
  value: StartPointValue | null
  error?: string
  onChange: (start: StartPointValue) => void
}

export function StartLocationPicker({
  value,
  error,
  onChange,
}: StartLocationPickerProps) {
  const {
    query,
    setQuery,
    country,
    setCountry,
    candidates,
    searchError,
    isSearching,
    searchAddress,
    chooseCandidate,
    pickFromMap,
  } = useStartSearch({ onSelectStart: onChange })

  const handleKeyDown = (event: React.KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "Enter") {
      event.preventDefault()
      void searchAddress()
    }
  }

  return (
    <div className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-[1fr_7rem_auto]">
        <div className="space-y-1.5">
          <Label htmlFor="start-search-input">Start location</Label>
          <Input
            id="start-search-input"
            placeholder="Address, city, or lat, lon"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={handleKeyDown}
          />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="start-country-input">Country (ISO)</Label>
          <Input
            id="start-country-input"
            placeholder="e.g. cz"
            maxLength={2}
            value={country}
            onChange={(e) => setCountry(e.target.value)}
            onKeyDown={handleKeyDown}
          />
        </div>
        <div className="flex items-end">
          <Button
            type="button"
            variant="secondary"
            disabled={isSearching}
            onClick={() => void searchAddress()}
            className="w-full sm:w-auto"
          >
            <Search className="size-4" />
            {isSearching ? "Searching..." : "Search"}
          </Button>
        </div>
      </div>

      {searchError && (
        <p className="text-xs text-destructive" role="alert">
          {searchError}
        </p>
      )}

      {candidates.length > 0 && (
        <div className="space-y-1.5">
          <p className="text-xs font-medium text-muted-foreground">
            Search results (select one):
          </p>
          <ul className="divide-y rounded-lg border">
            {candidates.map((candidate, index) => {
              const isSelected =
                value !== null &&
                Math.abs(value.lat - candidate.lat) < 1e-6 &&
                Math.abs(value.lon - candidate.lon) < 1e-6
              return (
                <li key={`${candidate.lat}-${candidate.lon}-${index}`}>
                  <button
                    type="button"
                    onClick={() => chooseCandidate(candidate)}
                    className={
                      isSelected
                        ? "flex w-full items-start justify-between gap-2 bg-accent px-3 py-2 text-left text-xs font-medium text-accent-foreground"
                        : "flex w-full items-start justify-between gap-2 px-3 py-2 text-left text-xs transition-colors hover:bg-muted/60"
                    }
                  >
                    <span className="line-clamp-2">{candidate.label}</span>
                    <span className="shrink-0 font-mono text-[11px] text-muted-foreground">
                      {candidate.lat.toFixed(4)}, {candidate.lon.toFixed(4)}
                    </span>
                  </button>
                </li>
              )
            })}
          </ul>
        </div>
      )}

      <div className="space-y-1.5">
        <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
          <span className="inline-flex items-center gap-1.5 text-muted-foreground">
            <MapPin className="size-3.5" />
            {value
              ? `Selected: ${value.label} (${value.lat.toFixed(5)}, ${value.lon.toFixed(5)})`
              : "Click anywhere on the map to set the start point"}
          </span>
          {value?.country_code && (
            <span className="rounded bg-muted px-1.5 py-0.5 font-mono text-[11px] uppercase">
              {value.country_code}
            </span>
          )}
        </div>

        <MapView
          className="h-64"
          center={value ? { lat: value.lat, lon: value.lon } : undefined}
          zoom={value ? 13 : 11}
          start={value}
          onMapClick={pickFromMap}
          showLegend={false}
          showBasemapSwitcher={true}
        />
      </div>

      {error && (
        <p className="text-xs text-destructive" role="alert">
          {error}
        </p>
      )}
    </div>
  )
}
