import { ChevronDown } from "lucide-react"
import { useEffect, useState, type ReactNode } from "react"
import { useSearchParams } from "react-router"

/**
 * Collapsed `<details>` that opens when the URL carries `?<param>=1`.
 * Children are rendered only while open, so heavy content costs nothing when closed.
 */
export function ParamDetails({
  param,
  title,
  testId,
  children,
}: {
  param: string
  title: string
  testId?: string
  children: ReactNode
}) {
  const [searchParams] = useSearchParams()
  const requested = searchParams.get(param) === "1"
  const [open, setOpen] = useState(requested)

  useEffect(() => {
    if (requested) setOpen(true)
  }, [requested])

  return (
    <details
      className="group rounded-xl border bg-card p-4"
      open={open}
      data-testid={testId}
      onToggle={(event) => setOpen(event.currentTarget.open)}
    >
      <summary className="flex min-h-11 cursor-pointer list-none items-center justify-between gap-2 text-lg font-semibold">
        <span>{title}</span>
        <ChevronDown
          className="size-5 shrink-0 transition-transform group-open:rotate-180"
          aria-hidden="true"
        />
      </summary>
      {open ? <div className="mt-4">{children}</div> : null}
    </details>
  )
}
