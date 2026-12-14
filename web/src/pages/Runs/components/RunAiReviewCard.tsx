import { Loader2, RefreshCw, Sparkles } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { useRequestRunReviewMutation, useRunReviewQuery } from "@/lib/queries"
import { RUN_AI_COPY } from "../aiCopy"

export function RunAiReviewCard({ runId }: { runId: string }) {
  const reviewQuery = useRunReviewQuery(runId)
  const mutation = useRequestRunReviewMutation(runId)
  const review = reviewQuery.data ?? null

  return (
    <Card size="sm">
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Sparkles className="size-4" aria-hidden="true" />
          <span>{RUN_AI_COPY.title}</span>
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-3 text-sm">
        {review ? (
          <>
            <p>{review.summary}</p>
            {review.plan_fit ? (
              <p className="text-muted-foreground">{review.plan_fit}</p>
            ) : null}
            <div className="grid gap-3 sm:grid-cols-2">
              {review.went_well.length > 0 ? (
                <div>
                  <h3 className="font-medium">{RUN_AI_COPY.wentWell}</h3>
                  <ul className="list-disc pl-5">
                    {review.went_well.map((point) => (
                      <li key={point}>{point}</li>
                    ))}
                  </ul>
                </div>
              ) : null}
              {review.next_time.length > 0 ? (
                <div>
                  <h3 className="font-medium">{RUN_AI_COPY.nextTime}</h3>
                  <ul className="list-disc pl-5">
                    {review.next_time.map((point) => (
                      <li key={point}>{point}</li>
                    ))}
                  </ul>
                </div>
              ) : null}
            </div>
          </>
        ) : (
          <p className="text-muted-foreground">{RUN_AI_COPY.intro}</p>
        )}

        {mutation.isPending ? (
          <p className="flex items-center gap-2" role="status">
            <Loader2 className="size-4 animate-spin" aria-hidden="true" />
            {RUN_AI_COPY.pending}
          </p>
        ) : null}
        {mutation.error ? (
          <p className="text-destructive" role="alert">
            {mutation.error.message}
          </p>
        ) : null}

        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="text-xs text-muted-foreground">
            {review ? RUN_AI_COPY.writtenBy(review.model) : null}
          </span>
          <Button
            type="button"
            size="sm"
            variant={review ? "outline" : "default"}
            disabled={mutation.isPending}
            onClick={() => mutation.mutate(Boolean(review))}
          >
            {review ? (
              <RefreshCw className="size-3.5" aria-hidden="true" />
            ) : (
              <Sparkles className="size-3.5" aria-hidden="true" />
            )}
            <span>{review ? RUN_AI_COPY.again : RUN_AI_COPY.ask}</span>
          </Button>
        </div>
      </CardContent>
    </Card>
  )
}
