import { Database, Loader2 } from "lucide-react"
import { useState } from "react"
import { toast } from "sonner"
import { Button } from "@/components/ui/button"
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import { copy } from "@/lib/copy"
import { useBuildDataMutation } from "@/lib/queries"
import { CountryCacheCard } from "./components/CountryCacheCard"
import { RebuildConfirmDialog } from "./components/RebuildConfirmDialog"
import { useDataStatusPolling } from "./hooks/useDataStatusPolling"

export function DataPage() {
  const statusQuery = useDataStatusPolling()
  const buildMutation = useBuildDataMutation()
  const [confirmCountry, setConfirmCountry] = useState<string | null>(null)
  const [activeCountry, setActiveCountry] = useState<string | null>(null)

  const countries = statusQuery.data?.countries ?? []
  const hasBuilding = countries.some((item) => item.state === "building")

  const handleConfirmRefresh = async () => {
    if (!confirmCountry) return
    const target = confirmCountry
    setActiveCountry(target)
    try {
      await buildMutation.mutateAsync({ country: target })
      toast.success(copy.data.buildStartedToast(target))
      setConfirmCountry(null)
    } catch (err) {
      const message =
        err instanceof Error ? err.message : copy.data.buildFailedToast
      toast.error(message)
    } finally {
      setActiveCountry(null)
    }
  }

  return (
    <div className="space-y-6">
      <div className="space-y-1">
        <h1 className="text-2xl font-semibold tracking-tight">{copy.data.title}</h1>
        <p className="text-sm text-muted-foreground">{copy.data.subtitle}</p>
      </div>

      {hasBuilding && (
        <div className="flex items-center gap-2 rounded-lg border border-blue-500/30 bg-blue-500/10 px-3 py-2 text-xs text-blue-800 dark:text-blue-300">
          <Loader2 className="size-4 shrink-0 animate-spin" />
          <span>{copy.data.pollingHint}</span>
        </div>
      )}

      {statusQuery.isPending ? (
        <Card>
          <CardContent className="flex items-center gap-2 py-8 text-sm text-muted-foreground">
            <Loader2 className="size-4 animate-spin" />
            <span>{copy.data.loading}</span>
          </CardContent>
        </Card>
      ) : statusQuery.isError ? (
        <Card>
          <CardHeader>
            <CardTitle>{copy.data.loadError}</CardTitle>
          </CardHeader>
          <CardContent>
            <Button
              type="button"
              variant="outline"
              onClick={() => void statusQuery.refetch()}
            >
              {copy.data.retry}
            </Button>
          </CardContent>
        </Card>
      ) : countries.length === 0 ? (
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-base">
              <Database className="size-4 text-muted-foreground" />
              <span>{copy.data.emptyTitle}</span>
            </CardTitle>
            <CardDescription>{copy.data.emptyDescription}</CardDescription>
          </CardHeader>
        </Card>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {countries.map((item) => (
            <CountryCacheCard
              key={item.country}
              item={item}
              isRefreshing={
                buildMutation.isPending && activeCountry === item.country
              }
              onRequestRefresh={setConfirmCountry}
            />
          ))}
        </div>
      )}

      <RebuildConfirmDialog
        country={confirmCountry}
        isPending={buildMutation.isPending}
        onCancel={() => setConfirmCountry(null)}
        onConfirm={() => void handleConfirmRefresh()}
      />
    </div>
  )
}

export default DataPage
