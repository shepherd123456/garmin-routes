import { AlertCircle, Compass, RefreshCw, SearchX } from "lucide-react"
import { Link } from "react-router"
import { Button, buttonVariants } from "@/components/ui/button"
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import { RESULTS_COPY } from "../copy"

export function ResultsNotFoundState() {
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <SearchX className="size-5 text-muted-foreground" aria-hidden="true" />
          <span>{RESULTS_COPY.states.notFoundTitle}</span>
        </CardTitle>
        <CardDescription>{RESULTS_COPY.states.notFoundDescription}</CardDescription>
      </CardHeader>
      <CardContent>
        <Link to="/" className={buttonVariants({ variant: "default" })}>
          {RESULTS_COPY.states.backHome}
        </Link>
      </CardContent>
    </Card>
  )
}

export function ResultsLoadingSkeleton() {
  return (
    <Card>
      <CardContent className="space-y-4 py-8">
        <div className="h-5 w-48 animate-pulse rounded bg-muted" />
        <div className="h-2 w-full animate-pulse rounded-full bg-muted" />
        <div className="h-64 w-full animate-pulse rounded-xl bg-muted" />
      </CardContent>
    </Card>
  )
}

interface ResultsErrorStateProps {
  message: string
  onRetry: () => void
}

export function ResultsErrorState({ message, onRetry }: ResultsErrorStateProps) {
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-destructive">
          <AlertCircle className="size-5" aria-hidden="true" />
          <span>{RESULTS_COPY.states.errorTitle}</span>
        </CardTitle>
        <CardDescription>{message}</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-wrap gap-3">
        <Button type="button" variant="outline" onClick={onRetry}>
          <RefreshCw className="size-4" aria-hidden="true" />
          <span>{RESULTS_COPY.states.retry}</span>
        </Button>
        <Link to="/" className={buttonVariants({ variant: "default" })}>
          {RESULTS_COPY.states.backHome}
        </Link>
      </CardContent>
    </Card>
  )
}

export function ResultsEmptyRoutesState() {
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Compass className="size-5 text-muted-foreground" aria-hidden="true" />
          <span>{RESULTS_COPY.states.emptyTitle}</span>
        </CardTitle>
        <CardDescription>{RESULTS_COPY.states.emptyDescription}</CardDescription>
      </CardHeader>
      <CardContent>
        <Link to="/" className={buttonVariants({ variant: "default" })}>
          {RESULTS_COPY.states.backHome}
        </Link>
      </CardContent>
    </Card>
  )
}
