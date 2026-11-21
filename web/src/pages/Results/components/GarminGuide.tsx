import { Watch } from "lucide-react"
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import { RESULTS_COPY } from "../copy"

export function GarminGuide() {
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Watch className="size-4 text-muted-foreground" aria-hidden="true" />
          <span>{RESULTS_COPY.guide.title}</span>
        </CardTitle>
        <CardDescription>{RESULTS_COPY.guide.subtitle}</CardDescription>
      </CardHeader>
      <CardContent>
        <ol className="list-inside list-decimal space-y-1.5 text-sm text-muted-foreground">
          {RESULTS_COPY.guide.steps.map((step) => (
            <li key={step}>{step}</li>
          ))}
        </ol>
      </CardContent>
    </Card>
  )
}
