import { ChevronDown, Compass, Smartphone, Upload, Usb } from "lucide-react"
import type { ReactNode } from "react"
import { Link } from "react-router"
import { buttonVariants } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { copy } from "@/lib/copy"
import { HOW_IT_WORKS_ICONS } from "@/lib/howItWorks"
import { cn } from "@/lib/utils"
import { GuideSteps } from "./GuideSteps"
import { GUIDE_COPY } from "./guideCopy"

const BIG_BUTTON = "h-11 px-4 text-base"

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

export function GuidePage() {
  return (
    <div className="mx-auto max-w-3xl space-y-10 text-base">
      <div className="space-y-1">
        <h1 className="text-3xl font-bold tracking-tight">{GUIDE_COPY.pageTitle}</h1>
        <p className="text-muted-foreground">{GUIDE_COPY.subtitle}</p>
      </div>

      <section className="space-y-4" aria-labelledby="guide-overview">
        <h2 id="guide-overview" className="text-2xl font-semibold">
          {GUIDE_COPY.overview.title}
        </h2>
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
                    <h3 className="text-lg font-semibold">
                      {index + 1}. {step.title}
                    </h3>
                    <p className="text-muted-foreground">{step.body}</p>
                  </div>
                </CardContent>
              </Card>
            )
          })}
        </div>
      </section>

      <section className="space-y-4" aria-labelledby="guide-from-watch">
        <h2 id="guide-from-watch" className="text-2xl font-semibold">
          {GUIDE_COPY.fromWatch.title}
        </h2>
        <GuideSteps />
      </section>

      <section className="space-y-3" aria-labelledby="guide-phone">
        <h2 id="guide-phone" className="flex items-center gap-2 text-2xl font-semibold">
          <Smartphone className="size-6 text-primary" aria-hidden="true" />
          {GUIDE_COPY.phoneOnly.title}
        </h2>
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
        <h2 id="guide-faq" className="text-2xl font-semibold">
          {GUIDE_COPY.faq.title}
        </h2>
        <div className="space-y-2">
          {GUIDE_COPY.faq.items.map((item) => (
            <Collapsible key={item.question} summary={item.question}>
              <p>{item.answer}</p>
            </Collapsible>
          ))}
        </div>
      </section>

      <div className="flex flex-wrap gap-3 border-t pt-6">
        <Link to="/upload" className={cn(buttonVariants(), BIG_BUTTON)}>
          <Upload className="size-5" aria-hidden="true" />
          <span>{GUIDE_COPY.toUpload}</span>
        </Link>
        <Link to="/" className={cn(buttonVariants({ variant: "outline" }), BIG_BUTTON)}>
          <Compass className="size-5" aria-hidden="true" />
          <span>{GUIDE_COPY.toGenerate}</span>
        </Link>
      </div>
    </div>
  )
}

export default GuidePage
