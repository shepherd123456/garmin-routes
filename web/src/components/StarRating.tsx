import { Star } from "lucide-react"
import { cn } from "@/lib/utils"

type StarRatingProps = {
  value: number | null
  onChange: (value: number | null) => void
  disabled?: boolean
  label: string
}

/** One to five stars; choosing the current value again takes the rating back. */
export function StarRating({ value, onChange, disabled, label }: StarRatingProps) {
  return (
    <div role="group" aria-label={label} className="inline-flex items-center gap-0.5">
      {[1, 2, 3, 4, 5].map((stars) => {
        const filled = value !== null && stars <= value
        return (
          <button
            key={stars}
            type="button"
            disabled={disabled}
            aria-pressed={value === stars}
            aria-label={`${stars} z 5`}
            title={value === stars ? "Zrušit hodnocení" : `${stars} z 5`}
            onClick={() => onChange(value === stars ? null : stars)}
            className="rounded p-0.5 text-amber-500 transition hover:scale-110 focus-visible:outline-2 focus-visible:outline-ring disabled:opacity-50"
          >
            <Star
              className={cn("size-5", filled ? "fill-current" : "fill-none")}
              aria-hidden="true"
            />
          </button>
        )
      })}
    </div>
  )
}
