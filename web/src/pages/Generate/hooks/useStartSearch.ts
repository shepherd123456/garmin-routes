import { useState } from "react"
import { toast } from "sonner"
import type { MapCoordinate } from "@/components/map"
import type { GeocodeCandidate } from "@/lib/api"
import { copy } from "@/lib/copy"
import { useGeocodeMutation } from "@/lib/queries"
import type { StartPointValue } from "../schema"

interface UseStartSearchOptions {
  country: string
  onSelectStart: (start: StartPointValue) => void
}

export function useStartSearch({
  country,
  onSelectStart,
}: UseStartSearchOptions) {
  const [query, setQuery] = useState("")
  const [candidates, setCandidates] = useState<GeocodeCandidate[]>([])
  const [searchError, setSearchError] = useState<string | null>(null)
  const geocode = useGeocodeMutation()

  const normalizedCountry = country.trim() ? country.trim().toLowerCase() : null

  const searchAddress = async () => {
    const trimmed = query.trim()
    if (!trimmed) {
      setSearchError(copy.generate.start.emptyQueryError)
      return
    }
    setSearchError(null)
    try {
      const results = await geocode.mutateAsync({
        query: trimmed,
        country: normalizedCountry,
      })
      setCandidates(results)
      if (results.length === 0) {
        setSearchError(copy.generate.start.notFoundError)
      } else if (results.length === 1) {
        const first = results[0]
        onSelectStart({
          lat: first.lat,
          lon: first.lon,
          label: first.label,
          country_code: first.country_code ?? normalizedCountry,
        })
      }
    } catch (err) {
      const message =
        err instanceof Error ? err.message : copy.generate.start.searchFailedError
      setSearchError(message)
      toast.error(message)
    }
  }

  const chooseCandidate = (candidate: GeocodeCandidate) => {
    onSelectStart({
      lat: candidate.lat,
      lon: candidate.lon,
      label: candidate.label,
      country_code: candidate.country_code ?? normalizedCountry,
    })
  }

  const pickFromMap = (coord: MapCoordinate) => {
    const label = `${coord.lat.toFixed(5)}, ${coord.lon.toFixed(5)}`
    onSelectStart({
      lat: coord.lat,
      lon: coord.lon,
      label,
      country_code: normalizedCountry,
    })
  }

  return {
    query,
    setQuery,
    candidates,
    searchError,
    isSearching: geocode.isPending,
    searchAddress,
    chooseCandidate,
    pickFromMap,
  }
}
