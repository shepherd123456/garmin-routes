import { useEffect, useState, type ReactNode } from "react"
import { useSearchParams } from "react-router"
import { CollapsibleCard } from "@ui"

/**
 * A collapsed card (web-kit CollapsibleCard) that opens when the URL carries `?<param>=1`.
 * Its body is first rendered at the first opening, so heavy content costs nothing while closed.
 */
export function ParamDetails({
  param,
  title,
  children,
}: {
  param: string
  title: string
  children: ReactNode
}) {
  const [searchParams] = useSearchParams()
  const requested = searchParams.get(param) === "1"
  const [open, setOpen] = useState(requested)

  useEffect(() => {
    if (requested) setOpen(true)
  }, [requested])

  return (
    <CollapsibleCard title={title} open={open} onOpenChange={setOpen}>
      {children}
    </CollapsibleCard>
  )
}
