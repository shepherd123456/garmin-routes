import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"

export function GeneratePage() {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Generate Running Loops</CardTitle>
        <CardDescription>
          Choose a starting location, target distance range, and route profiles.
        </CardDescription>
      </CardHeader>
      <CardContent className="text-sm text-muted-foreground">
        Route planner form and start-point map will appear here.
      </CardContent>
    </Card>
  )
}

export default GeneratePage
