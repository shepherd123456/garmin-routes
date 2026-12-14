import { Compass, Navigation, Trees } from "lucide-react"
import type {
  Control,
  FieldErrors,
  UseFormRegister,
  UseFormSetValue,
  UseFormWatch,
} from "react-hook-form"
import { PROFILE_COLORS } from "@/components/map"
import { Button } from "@/components/ui/button"
import { copy } from "@/lib/copy"
import { cn } from "@/lib/utils"
import { ALL_PROFILES, type RouteProfile } from "@/stores/ui"
import type { GenerateFormValues } from "../schema"
import { AdvancedOptionsSection } from "./AdvancedOptionsSection"

const QUICK_DISTANCES = [5, 8, 10, 12, 15, 20] as const
const TERRAINS = ["any", "flat", "hilly"] as const

const PROFILE_ICONS: Record<RouteProfile, typeof Trees> = {
  nature: Trees,
  mixed: Compass,
  far: Navigation,
}

interface RouteParametersFieldsProps {
  control: Control<GenerateFormValues>
  register: UseFormRegister<GenerateFormValues>
  watch: UseFormWatch<GenerateFormValues>
  setValue: UseFormSetValue<GenerateFormValues>
  errors: FieldErrors<GenerateFormValues>
  country: string
  onCountryChange: (value: string) => void
}

export function RouteParametersFields({
  control,
  register,
  watch,
  setValue,
  errors,
  country,
  onCountryChange,
}: RouteParametersFieldsProps) {
  const minKm = watch("min_km")
  const maxKm = watch("max_km")
  const selectedProfiles = watch("profiles")
  const terrain = watch("terrain")

  const applyQuickDistance = (targetKm: number) => {
    const lo = Math.round(targetKm * 0.9 * 10) / 10
    const hi = Math.round(targetKm * 1.1 * 10) / 10
    setValue("min_km", lo, { shouldValidate: true })
    setValue("max_km", hi, { shouldValidate: true })
  }

  const toggleProfile = (profile: RouteProfile) => {
    const isSelected = selectedProfiles.includes(profile)
    const next = isSelected
      ? selectedProfiles.filter((item) => item !== profile)
      : [...selectedProfiles, profile]
    setValue("profiles", next, { shouldValidate: true })
  }

  return (
    <div className="space-y-6">
      <section className="space-y-3">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 className="text-base font-semibold tracking-tight">{copy.generate.step2Title}</h2>
          <span className="font-mono text-xs text-muted-foreground">
            {copy.generate.distance.rangeSummary(minKm, maxKm)}
          </span>
        </div>

        <div
          className="flex flex-wrap gap-2"
          role="group"
          aria-label={copy.generate.distance.quickLabel}
        >
          {QUICK_DISTANCES.map((km) => {
            const expectedMin = Math.round(km * 0.9 * 10) / 10
            const expectedMax = Math.round(km * 1.1 * 10) / 10
            const isActive =
              Math.abs(minKm - expectedMin) < 0.05 && Math.abs(maxKm - expectedMax) < 0.05
            return (
              <Button
                key={km}
                type="button"
                variant={isActive ? "default" : "outline"}
                aria-pressed={isActive}
                onClick={() => applyQuickDistance(km)}
              >
                {copy.generate.distance.quickKm(km)}
              </Button>
            )
          })}
        </div>
      </section>

      <section className="space-y-3">
        <h2 className="text-base font-semibold tracking-tight">{copy.generate.step3Title}</h2>

        <div className="grid gap-3 sm:grid-cols-3">
          {ALL_PROFILES.map((profile) => {
            const checked = selectedProfiles.includes(profile)
            const Icon = PROFILE_ICONS[profile]
            const profileCopy = copy.generate.profiles[profile]
            return (
              <button
                key={profile}
                type="button"
                aria-pressed={checked}
                onClick={() => toggleProfile(profile)}
                className={cn(
                  "flex flex-col items-start gap-2 rounded-xl border p-4 text-left transition-colors",
                  checked
                    ? "border-primary bg-primary/5 ring-1 ring-primary"
                    : "border-border bg-card opacity-70 hover:opacity-100",
                )}
              >
                <div className="flex w-full items-center justify-between gap-2">
                  <span className="inline-flex items-center gap-2 text-sm font-semibold">
                    <Icon className="size-4 shrink-0" />
                    {profileCopy.title}
                  </span>
                  <span
                    className="inline-block size-2.5 shrink-0 rounded-full"
                    style={{ backgroundColor: PROFILE_COLORS[profile] }}
                  />
                </div>
                <p className="text-xs leading-relaxed text-muted-foreground">
                  {profileCopy.description}
                </p>
              </button>
            )
          })}
        </div>

        {errors.profiles && (
          <p className="text-xs text-destructive" role="alert">
            {errors.profiles.message}
          </p>
        )}

        <div className="space-y-2">
          <div
            className="flex flex-wrap items-center gap-2"
            role="group"
            aria-label={copy.generate.terrain.label}
          >
            <span className="mr-1 text-sm font-medium">{copy.generate.terrain.label}</span>
            {TERRAINS.map((value) => (
              <Button
                key={value}
                type="button"
                size="sm"
                variant={terrain === value ? "default" : "outline"}
                aria-pressed={terrain === value}
                onClick={() => setValue("terrain", value)}
              >
                {copy.generate.terrain.options[value]}
              </Button>
            ))}
          </div>
          <p className="text-xs text-muted-foreground">{copy.generate.terrain.help}</p>
        </div>
      </section>

      <AdvancedOptionsSection
        control={control}
        register={register}
        watch={watch}
        setValue={setValue}
        errors={errors}
        country={country}
        onCountryChange={onCountryChange}
      />
    </div>
  )
}
