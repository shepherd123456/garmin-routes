import { useState } from "react"
import { toast } from "sonner"
import type { MapCoordinate } from "@/components/map"
import type { GeocodeCandidate } from "@/lib/api"
import { useGeocodeMutation } from "@/lib/queries"
import type { StartPointValue } from "../schema"

interface UseStartSearchOptions {
  onSelectStart: (start: StartPointValue) => void
}

export function useStartSearch({ onSelectStart }: UseStartSearchOptions) {
  const [query, setQuery] = useState("")
  const [country, setCountry] = useState("")
  const [candidates, setCandidates] = useState<GeocodeCandidate[]>([])
  const [searchError, setSearchError] = useState<string | null>(null)
  const geocode = useGeocodeMutation()

  const searchAddress = async () => {
    const trimmed = query.trim()
    if (!trimmed) {
      setSearchError("Enter an address, place name, or 'lat, lon'")
      return
    }
    setSearchError(null)
    try {
      const results = await geocode.mutateAsync({
        query: trimmed,
        country: country.trim() ? country.trim().toLowerCase() : null,
      })
      setCandidates(results)
      if (results.length === 0) {
        setSearchError("No matching locations found")
      } else if (results.length === 1) {
        const first = results[0]
        onSelectStart({
          lat: first.lat,
          lon: first.lon,
          label: first.label,
          country_code: first.country_code ?? null,
        })
      }
    } catch (err) {
      const message = err instanceof Error ? err.message : "Geocoding request failed"
      setSearchError(message)
      toast.error(message)
    }
  }

  const chooseCandidate = (candidate: GeocodeCandidate) => {
    onSelectStart({
      lat: candidate.lat,
      lon: candidate.lon,
      label: candidate.label,
      country_code: candidate.country_code ?? null,
    })
  }

  const pickFromMap = (coord: MapCoordinate) => {
    const label = `${coord.lat.toFixed(5)}, ${coord.lon.toFixed(5)}`
    onSelectStart({
      lat: coord.lat,
      lon: coord.lon,
      label,
      country_code: country.trim() ? country.trim().toLowerCase() : null,
    })
  }

  return {
    query,
    setQuery,
    country,
    setCountry,
    candidates,
    searchError,
    isSearching: geocode.isPending,
    searchAddress,
    chooseCandidate,
    pickFromMap,
  }
}
