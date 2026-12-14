import { RefreshCw } from "lucide-react"
import type { TileCacheStatus } from "@/lib/api"
import { copy } from "@/lib/copy"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { cn } from "@/lib/utils"

interface CountryCacheCardProps {
  item: TileCacheStatus
  isRefreshing: boolean
  onRequestRefresh: (country: string) => void
}

const STATE_STYLES: Record<TileCacheStatus["state"], string> = {
  ready: "border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-400",
  building: "border-blue-500/30 bg-blue-500/10 text-blue-700 dark:text-blue-300",
  missing: "border-border bg-muted text-muted-foreground",
  error: "border-destructive/30 bg-destructive/10 text-destructive",
}

function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) {
    return copy.data.unknownSize
  }
  const units = ["B", "KB", "MB", "GB", "TB"]
  let value = bytes
  let unitIndex = 0
  while (value >= 1024 && unitIndex < units.length - 1) {
    value /= 1024
    unitIndex += 1
  }
  const formatted = unitIndex === 0 ? value.toFixed(0) : value.toFixed(1)
  return `${formatted} ${units[unitIndex]}`
}

/** Days since the map was built, when it is old enough to warn about. */
export function staleMapDays(
  iso: string | null | undefined,
  now: Date = new Date(),
): number | null {
  if (!iso) return null
  const built = new Date(iso).getTime()
  if (Number.isNaN(built)) return null
  const days = Math.floor((now.getTime() - built) / 86_400_000)
  return days >= copy.data.staleAfterDays ? days : null
}

function formatDate(iso: string | null | undefined): string {
  if (!iso) return copy.data.unknownDate
  const parsed = new Date(iso)
  if (Number.isNaN(parsed.getTime())) return iso
  return parsed.toLocaleString("cs-CZ")
}

export function CountryCacheCard({ item, isRefreshing, onRequestRefresh }: CountryCacheCardProps) {
  const isBuilding = item.state === "building"
  const staleDays = item.state === "ready" ? staleMapDays(item.built_at) : null

  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between gap-2 space-y-0">
        <CardTitle className="font-mono text-base uppercase">{item.country}</CardTitle>
        <Badge variant="outline" className={cn(STATE_STYLES[item.state])}>
          {copy.data.states[item.state]}
        </Badge>
      </CardHeader>
      <CardContent className="space-y-4">
        <dl className="grid grid-cols-2 gap-2 text-xs">
          <div>
            <dt className="text-muted-foreground">{copy.data.sizeLabel}</dt>
            <dd className="font-mono font-medium">{formatBytes(item.size_bytes)}</dd>
          </div>
          <div>
            <dt className="text-muted-foreground">{copy.data.builtAtLabel}</dt>
            <dd className="font-medium">{formatDate(item.built_at)}</dd>
          </div>
        </dl>

        {staleDays !== null && (
          <p className="rounded-md border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs text-amber-800 dark:text-amber-300">
            {copy.data.staleHint(staleDays)}
          </p>
        )}

        {item.message && <p className="text-xs text-muted-foreground">{item.message}</p>}

        <Button
          type="button"
          variant="outline"
          disabled={isBuilding || isRefreshing}
          onClick={() => onRequestRefresh(item.country)}
          className="w-full"
        >
          <RefreshCw className={cn("size-4", (isBuilding || isRefreshing) && "animate-spin")} />
          {isRefreshing ? copy.data.refreshingButton : copy.data.refreshButton}
        </Button>
      </CardContent>
    </Card>
  )
}
