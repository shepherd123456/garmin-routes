import { useQuery } from "@tanstack/react-query"
import { fetchDataStatus, type TileCacheStatus } from "@/lib/api"
import { queryKeys } from "@/lib/queries"

export type CountryDataAvailability =
  | { status: "idle" }
  | { status: "loading" }
  | { status: "ready"; entry: TileCacheStatus }
  | { status: "building"; entry: TileCacheStatus }
  | { status: "missing"; entry?: TileCacheStatus }

export function useCountryDataAvailability(
  countryCode: string | null | undefined,
): CountryDataAvailability {
  const normalized = countryCode?.trim().toLowerCase() ?? ""

  const query = useQuery({
    queryKey: queryKeys.dataStatus,
    queryFn: fetchDataStatus,
    enabled: normalized.length > 0,
  })

  if (!normalized) {
    return { status: "idle" }
  }

  if (query.isPending || !query.data) {
    return { status: "loading" }
  }

  const entry = query.data.countries.find(
    (item) => item.country.trim().toLowerCase() === normalized,
  )

  if (!entry || entry.state === "missing" || entry.state === "error") {
    return { status: "missing", entry }
  }

  if (entry.state === "building") {
    return { status: "building", entry }
  }

  return { status: "ready", entry }
}
