import { useQuery } from "@tanstack/react-query"
import { fetchDataStatus } from "@/lib/api"
import { queryKeys } from "@/lib/queries"

export function useDataStatusPolling() {
  return useQuery({
    queryKey: queryKeys.dataStatus,
    queryFn: fetchDataStatus,
    refetchInterval: (query) =>
      query.state.data?.countries.some((item) => item.state === "building")
        ? 5000
        : false,
  })
}
