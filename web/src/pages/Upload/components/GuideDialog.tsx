import { CircleHelp } from "lucide-react"
import { Link } from "react-router"
import { Button, buttonVariants } from "@/components/ui/button"
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog"
import { cn } from "@/lib/utils"
import { GuideSteps } from "@/pages/Guide/GuideSteps"
import { GUIDE_COPY } from "@/pages/Guide/guideCopy"

/** The prominent "Jak ho získám?" button and the step-by-step dialog it opens. */
export function GuideDialog() {
  const copy = GUIDE_COPY.dialog
  return (
    <Dialog>
      <DialogTrigger
        render={
          <Button
            type="button"
            variant="secondary"
            className="h-11 w-full justify-start px-4 text-base whitespace-normal"
          />
        }
      >
        <CircleHelp className="size-5" aria-hidden="true" />
        <span>{copy.open}</span>
      </DialogTrigger>
      <DialogContent className="max-w-xl">
        <DialogHeader>
          <DialogTitle className="text-xl">{copy.title}</DialogTitle>
        </DialogHeader>
        <GuideSteps />
        <DialogFooter>
          <Link
            to="/guide"
            className={cn(buttonVariants({ variant: "outline" }), "h-11 px-4 text-base")}
          >
            {copy.fullGuide}
          </Link>
          <DialogClose render={<Button type="button" className="h-11 px-4 text-base" />}>
            {copy.close}
          </DialogClose>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
