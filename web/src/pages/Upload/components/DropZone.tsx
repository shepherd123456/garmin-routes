import { FileUp, Loader2 } from "lucide-react"
import { useRef, useState, type ChangeEvent, type DragEvent } from "react"
import { FriendlyErrorCard } from "@/components/FriendlyErrorCard"
import { Card, CardContent } from "@/components/ui/card"
import type { FriendlyError } from "@/lib/friendlyError"
import { cn } from "@/lib/utils"
import { UPLOAD_COPY } from "../copy"
import { ACCEPTED_EXTENSIONS, hasAcceptedExtension } from "../files"
import { GuideDialog } from "./GuideDialog"

interface DropZoneProps {
  busy: boolean
  error: FriendlyError | null
  onFile: (file: File) => void
  /** A file of a type the app cannot read; nothing was sent. */
  onReject: () => void
  /** "Zkusit znovu": clears the failure before another file is picked. */
  onRetry: () => void
}

export function DropZone({ busy, error, onFile, onReject, onRetry }: DropZoneProps) {
  const copy = UPLOAD_COPY.drop
  const inputRef = useRef<HTMLInputElement | null>(null)
  const [dragging, setDragging] = useState(false)

  const take = (file: File | undefined) => {
    if (!file) return
    if (!hasAcceptedExtension(file.name)) {
      onReject()
      return
    }
    onFile(file)
  }

  const handleChange = (event: ChangeEvent<HTMLInputElement>) => {
    take(event.target.files?.[0])
    // The same file can then be picked again after a failure.
    event.target.value = ""
  }

  const handleDrop = (event: DragEvent<HTMLElement>) => {
    event.preventDefault()
    setDragging(false)
    if (busy) return
    take(event.dataTransfer.files[0])
  }

  return (
    <Card>
      <CardContent className="space-y-4 pt-6 text-base">
        <GuideDialog />

        <label
          data-testid="drop-zone"
          onDragOver={(event) => {
            event.preventDefault()
            setDragging(true)
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={handleDrop}
          className={cn(
            "flex cursor-pointer flex-col items-center gap-3 rounded-xl border-2 border-dashed p-8 text-center transition-colors",
            dragging ? "border-primary bg-primary/5" : "border-border hover:bg-accent/40",
            busy && "pointer-events-none opacity-70",
          )}
        >
          {busy ? (
            <Loader2 className="size-8 animate-spin text-primary" aria-hidden="true" />
          ) : (
            <FileUp className="size-8 text-primary" aria-hidden="true" />
          )}
          <span className="max-w-md font-medium">{busy ? copy.uploading : copy.title}</span>
          <span className="text-sm text-muted-foreground">{copy.hint}</span>
          <input
            ref={inputRef}
            type="file"
            className="sr-only"
            aria-label={copy.inputLabel}
            accept={ACCEPTED_EXTENSIONS.join(",")}
            disabled={busy}
            onChange={handleChange}
          />
        </label>

        <p className="text-sm text-muted-foreground">{copy.fileHint}</p>

        {error ? (
          <FriendlyErrorCard
            error={error}
            busy={busy}
            onRetry={() => {
              onRetry()
              inputRef.current?.click()
            }}
          />
        ) : null}
      </CardContent>
    </Card>
  )
}
