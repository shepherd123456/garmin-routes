import { Download, Footprints, Upload, Watch } from "lucide-react"
import { Link } from "react-router"
import { Button, buttonVariants } from "@/components/ui/button"
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { routeGpxUrl } from "@/lib/api"
import { RESULTS_COPY } from "../copy"

interface RunRouteDialogProps {
  routeId: string | null
  open: boolean
  onOpenChange: (open: boolean) => void
}

const STEP_ICONS = [Watch, Footprints, Upload]

export function RunRouteDialog({ routeId, open, onOpenChange }: RunRouteDialogProps) {
  const copy = RESULTS_COPY.runDialog
  const steps = [
    { title: copy.step1, help: copy.step1Help },
    { title: copy.step2, help: copy.step2Help },
    { title: copy.step3, help: copy.step3Help },
  ]

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent aria-label={copy.title}>
        <DialogHeader>
          <DialogTitle>{copy.title}</DialogTitle>
          <DialogDescription>{copy.subtitle}</DialogDescription>
        </DialogHeader>

        <ol className="space-y-3">
          {steps.map((step, index) => {
            const Icon = STEP_ICONS[index]
            return (
              <li key={step.title} className="flex gap-3 rounded-lg border p-3">
                <Icon className="mt-0.5 size-4 shrink-0 text-primary" aria-hidden="true" />
                <div className="space-y-1">
                  <p className="font-medium">{step.title}</p>
                  <p className="text-xs text-muted-foreground">{step.help}</p>
                </div>
              </li>
            )
          })}
        </ol>

        <DialogFooter>
          {routeId ? (
            <a
              href={routeGpxUrl(routeId)}
              download
              className={buttonVariants({ variant: "outline", size: "sm" })}
            >
              <Download className="size-3.5" aria-hidden="true" />
              <span>{copy.downloadAgain}</span>
            </a>
          ) : null}
          <Link
            to={routeId ? `/upload?route=${encodeURIComponent(routeId)}` : "/upload"}
            className={buttonVariants({ size: "sm" })}
          >
            <Upload className="size-3.5" aria-hidden="true" />
            <span>{copy.uploadLink}</span>
          </Link>
          <DialogClose
            render={
              <Button type="button" variant="ghost" size="sm">
                {copy.close}
              </Button>
            }
          />
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
