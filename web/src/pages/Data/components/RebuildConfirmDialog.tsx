import { useEffect } from "react"
import { Button } from "@/components/ui/button"
import { copy } from "@/lib/copy"

interface RebuildConfirmDialogProps {
  country: string | null
  isPending: boolean
  onCancel: () => void
  onConfirm: () => void
}

export function RebuildConfirmDialog({
  country,
  isPending,
  onCancel,
  onConfirm,
}: RebuildConfirmDialogProps) {
  useEffect(() => {
    if (!country) return
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !isPending) {
        onCancel()
      }
    }
    window.addEventListener("keydown", handleKeyDown)
    return () => window.removeEventListener("keydown", handleKeyDown)
  }, [country, isPending, onCancel])

  if (!country) {
    return null
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="rebuild-dialog-title"
      aria-describedby="rebuild-dialog-description"
    >
      <div className="w-full max-w-md space-y-4 rounded-xl border bg-background p-6 shadow-lg">
        <div className="space-y-2">
          <h2 id="rebuild-dialog-title" className="text-base font-semibold">
            {copy.data.confirmDialog.title(country)}
          </h2>
          <p
            id="rebuild-dialog-description"
            className="text-sm text-muted-foreground"
          >
            {copy.data.confirmDialog.description}
          </p>
        </div>
        <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <Button
            type="button"
            variant="outline"
            disabled={isPending}
            onClick={onCancel}
          >
            {copy.data.confirmDialog.cancel}
          </Button>
          <Button type="button" disabled={isPending} onClick={onConfirm}>
            {isPending
              ? copy.data.refreshingButton
              : copy.data.confirmDialog.confirm}
          </Button>
        </div>
      </div>
    </div>
  )
}
