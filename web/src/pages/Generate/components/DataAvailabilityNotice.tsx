import { AlertTriangle, CheckCircle2, Loader2 } from "lucide-react"
import { copy } from "@/lib/copy"
import { useCountryDataAvailability } from "../hooks/useCountryDataAvailability"

interface DataAvailabilityNoticeProps {
  countryCode: string | null | undefined
}

export function DataAvailabilityNotice({
  countryCode,
}: DataAvailabilityNoticeProps) {
  const availability = useCountryDataAvailability(countryCode)

  if (availability.status === "idle" || availability.status === "loading") {
    return null
  }

  if (availability.status === "ready") {
    return (
      <div className="inline-flex items-center gap-1.5 rounded-md border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-1 text-xs font-medium text-emerald-700 dark:text-emerald-400">
        <CheckCircle2 className="size-3.5 shrink-0" />
        <span>{copy.generate.dataAvailability.readyNotice}</span>
      </div>
    )
  }

  if (availability.status === "building") {
    return (
      <div className="flex items-start gap-2 rounded-lg border border-blue-500/30 bg-blue-500/10 p-3 text-xs text-blue-800 dark:text-blue-300">
        <Loader2 className="mt-0.5 size-4 shrink-0 animate-spin" />
        <span>{copy.generate.dataAvailability.buildingNotice}</span>
      </div>
    )
  }

  return (
    <div
      role="status"
      className="flex items-start gap-2 rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-xs text-amber-900 dark:text-amber-200"
    >
      <AlertTriangle className="mt-0.5 size-4 shrink-0" />
      <span>{copy.generate.dataAvailability.missingNotice}</span>
    </div>
  )
}
