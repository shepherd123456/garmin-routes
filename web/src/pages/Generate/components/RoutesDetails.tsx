import { usePublicMode } from "@/lib/queries"
import { RoutesList } from "@/pages/Routes/RoutesList"
import { ParamDetails } from "./ParamDetails"

/** Earlier routes, collapsed; the list (and its map queries) loads only once opened. */
export function RoutesDetails() {
  const isPublic = usePublicMode()
  if (isPublic) return null
  return (
    <ParamDetails param="trasy" title="Dřívější trasy" testId="routes-details">
      <RoutesList />
    </ParamDetails>
  )
}
