import { MapPin, Search } from "lucide-react"
import { MapView } from "@/components/map"
import { Button, Input, Label } from "@ui"
import { copy } from "@/lib/copy"
import { useStartSearch } from "../hooks/useStartSearch"
import type { StartPointValue } from "../schema"

interface StartLocationPickerProps {
  value: StartPointValue | null
  country: string
  error?: string
  onChange: (start: StartPointValue) => void
}

export function StartLocationPicker({
  value,
  country,
  error,
  onChange,
}: StartLocationPickerProps) {
  const {
    query,
    setQuery,
    candidates,
    searchError,
    isSearching,
    searchAddress,
    chooseCandidate,
    pickFromMap,
  } = useStartSearch({ country, onSelectStart: onChange })

  const handleKeyDown = (event: React.KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "Enter") {
      event.preventDefault()
      void searchAddress()
    }
  }

  return (
    <section className="space-y-4">
      <h2 className="text-base font-semibold tracking-tight">
        {copy.generate.step1Title}
      </h2>

      <div className="flex flex-col gap-2 sm:flex-row sm:items-end">
        <div className="flex-1 space-y-1.5">
          <Label htmlFor="start-search-input">
            {copy.generate.start.searchLabel}
          </Label>
          <Input
            id="start-search-input"
            placeholder={copy.generate.start.searchPlaceholder}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={handleKeyDown}
          />
        </div>
        <Button
          type="button"
          variant="secondary"
          disabled={isSearching}
          onClick={() => void searchAddress()}
          className="w-full sm:w-auto"
        >
          <Search className="size-4" />
          {isSearching
            ? copy.generate.start.searchingButton
            : copy.generate.start.searchButton}
        </Button>
      </div>

      {searchError && (
        <p className="text-xs text-destructive" role="alert">
          {searchError}
        </p>
      )}

      {candidates.length > 0 && (
        <div className="space-y-1.5">
          <p className="text-xs font-medium text-muted-foreground">
            {copy.generate.start.resultsHeading}
          </p>
          {candidates[0].approximate && (
            <p className="text-xs" role="status">
              {copy.generate.start.approximateHint}
            </p>
          )}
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
              ? `${copy.generate.start.selectedPrefix} ${value.label} (${value.lat.toFixed(5)}, ${value.lon.toFixed(5)})`
              : copy.generate.start.mapHint}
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
    </section>
  )
}
