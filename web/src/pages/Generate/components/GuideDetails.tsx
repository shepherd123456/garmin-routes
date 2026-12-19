import { ChevronDown, Smartphone, Usb } from "lucide-react"
import type { ReactNode } from "react"
import { Card, CardContent } from "@ui"
import { copy } from "@/lib/copy"
import { HOW_IT_WORKS_ICONS } from "@/lib/howItWorks"
import { GuideSteps } from "@/pages/Guide/GuideSteps"
import { GUIDE_COPY } from "@/pages/Guide/guideCopy"
import { ParamDetails } from "./ParamDetails"

function Collapsible({ summary, children }: { summary: ReactNode; children: ReactNode }) {
  return (
    <details className="group rounded-xl border bg-card p-4">
      <summary className="flex min-h-11 cursor-pointer list-none items-center justify-between gap-2 font-medium">
        <span>{summary}</span>
        <ChevronDown
          className="size-5 shrink-0 transition-transform group-open:rotate-180"
          aria-hidden="true"
        />
      </summary>
      <div className="mt-2 text-muted-foreground">{children}</div>
    </details>
  )
}

export function GuideDetails() {
  return (
    <ParamDetails param="navod" title="Jak to funguje" testId="guide-details">
      <div className="space-y-10 text-base">
        <section className="space-y-4" aria-labelledby="guide-overview">
          <h3 id="guide-overview" className="text-xl font-semibold">
            {GUIDE_COPY.overview.title}
          </h3>
          <div className="grid gap-3 sm:grid-cols-2">
            {copy.howItWorks.steps.map((step, index) => {
              const Icon = HOW_IT_WORKS_ICONS[index]
              return (
                <Card key={step.title}>
                  <CardContent className="flex items-start gap-3">
                    <span
                      className="flex size-11 shrink-0 items-center justify-center rounded-full bg-primary/10 text-primary"
                      aria-hidden="true"
                    >
                      <Icon className="size-6" />
                    </span>
                    <div className="space-y-1">
                      <h4 className="text-lg font-semibold">
                        {index + 1}. {step.title}
                      </h4>
                      <p className="text-muted-foreground">{step.body}</p>
                    </div>
                  </CardContent>
                </Card>
              )
            })}
          </div>
        </section>

        <section className="space-y-4" aria-labelledby="guide-from-watch">
          <h3 id="guide-from-watch" className="text-xl font-semibold">
            {GUIDE_COPY.fromWatch.title}
          </h3>
          <GuideSteps />
        </section>

        <section className="space-y-3" aria-labelledby="guide-phone">
          <h3 id="guide-phone" className="flex items-center gap-2 text-xl font-semibold">
            <Smartphone className="size-6 text-primary" aria-hidden="true" />
            {GUIDE_COPY.phoneOnly.title}
          </h3>
          {GUIDE_COPY.phoneOnly.paragraphs.map((paragraph) => (
            <p key={paragraph}>{paragraph}</p>
          ))}
        </section>

        <Collapsible
          summary={
            <span className="flex items-center gap-2">
              <Usb className="size-5 text-primary" aria-hidden="true" />
              {GUIDE_COPY.usb.title}
            </span>
          }
        >
          <p>{GUIDE_COPY.usb.body}</p>
        </Collapsible>

        <section className="space-y-3" aria-labelledby="guide-faq">
          <h3 id="guide-faq" className="text-xl font-semibold">
            {GUIDE_COPY.faq.title}
          </h3>
          <div className="space-y-2">
            {GUIDE_COPY.faq.items.map((item) => (
              <Collapsible key={item.question} summary={item.question}>
                <p>{item.answer}</p>
              </Collapsible>
            ))}
          </div>
        </section>
      </div>
    </ParamDetails>
  )
}
