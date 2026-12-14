import { Button } from "@/components/ui/button"

interface ChoiceGroupProps<T extends string | number> {
  label: string
  options: readonly T[]
  value: string | number
  optionLabel: (option: T) => string
  onChange: (option: T) => void
}

/** A labelled row of toggle buttons where exactly one option is pressed. */
export function ChoiceGroup<T extends string | number>({
  label,
  options,
  value,
  optionLabel,
  onChange,
}: ChoiceGroupProps<T>) {
  return (
    <div className="flex flex-wrap items-center gap-2" role="group" aria-label={label}>
      <span className="mr-1 text-sm font-medium">{label}</span>
      {options.map((option) => (
        <Button
          key={option}
          type="button"
          size="sm"
          variant={value === option ? "default" : "outline"}
          aria-pressed={value === option}
          onClick={() => onChange(option)}
        >
          {optionLabel(option)}
        </Button>
      ))}
    </div>
  )
}
