import { ChevronDown, FileUp, Loader2 } from "lucide-react"
import { useRef, useState, type ChangeEvent, type DragEvent } from "react"
import { Card, CardContent } from "@/components/ui/card"
import { cn } from "@/lib/utils"
import { UPLOAD_COPY } from "../copy"
import { ACCEPTED_EXTENSIONS, hasAcceptedExtension } from "../files"

interface DropZoneProps {
  busy: boolean
  error: string | null
  onFile: (file: File) => void
  onReject: (message: string) => void
}

export function DropZone({ busy, error, onFile, onReject }: DropZoneProps) {
  const copy = UPLOAD_COPY.drop
  const inputRef = useRef<HTMLInputElement | null>(null)
  const [dragging, setDragging] = useState(false)

  const take = (file: File | undefined) => {
    if (!file) return
    if (!hasAcceptedExtension(file.name)) {
      onReject(copy.badType)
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
      <CardContent className="space-y-4 pt-6">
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

        {error ? (
          <p role="alert" className="text-sm text-destructive">
            {error}
          </p>
        ) : null}

        <details className="group rounded-lg border p-3 text-sm">
          <summary className="flex cursor-pointer list-none items-center justify-between gap-2 font-medium">
            <span>{copy.howTitle}</span>
            <ChevronDown
              className="size-4 transition-transform group-open:rotate-180"
              aria-hidden="true"
            />
          </summary>
          <p className="mt-2 text-muted-foreground">{copy.howBody}</p>
        </details>
      </CardContent>
    </Card>
  )
}
