import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"

export function DataPage() {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Offline Map Data</CardTitle>
        <CardDescription>
          Country OpenStreetMap tile caches used for fast local route generation.
        </CardDescription>
      </CardHeader>
      <CardContent className="text-sm text-muted-foreground">
        Tile cache status and rebuild controls will appear here.
      </CardContent>
    </Card>
  )
}

export default DataPage
