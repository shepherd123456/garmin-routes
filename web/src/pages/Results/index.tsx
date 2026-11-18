import { useEffect } from "react"
import { useParams } from "react-router"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { useUiStore } from "@/stores/ui"

export function ResultsPage() {
  const { jobId } = useParams<{ jobId: string }>()
  const setSelectedRouteId = useUiStore((state) => state.setSelectedRouteId)

  useEffect(() => {
    setSelectedRouteId(null)
  }, [jobId, setSelectedRouteId])

  return (
    <Card>
      <CardHeader>
        <CardTitle>Results</CardTitle>
        <CardDescription>Job ID: {jobId ?? "unknown"}</CardDescription>
      </CardHeader>
      <CardContent className="text-sm text-muted-foreground">
        Job progress, interactive route map, and GPX downloads will appear here.
      </CardContent>
    </Card>
  )
}

export default ResultsPage
