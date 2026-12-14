import { Compass, Navigation, Trees } from "lucide-react"
import {
  Controller,
  type Control,
  type FieldErrors,
  type UseFormRegister,
  type UseFormSetValue,
  type UseFormWatch,
} from "react-hook-form"
import { PROFILE_COLORS } from "@/components/map"
import { Button } from "@/components/ui/button"
import { Label } from "@/components/ui/label"
import { Switch } from "@/components/ui/switch"
import { copy } from "@/lib/copy"
import { cn } from "@/lib/utils"
import { ALL_PROFILES, type RouteProfile } from "@/stores/ui"
import { PATH_WIDTHS, STRAIGHTNESS_LEVELS, type GenerateFormValues } from "../schema"
import { AdvancedOptionsSection } from "./AdvancedOptionsSection"
import { ChoiceGroup } from "./ChoiceGroup"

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
  const minPathWidth = watch("min_path_width_m")
  const straightness = watch("straightness")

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
          <ChoiceGroup
            label={copy.generate.terrain.label}
            options={TERRAINS}
            value={terrain}
            optionLabel={(value) => copy.generate.terrain.options[value]}
            onChange={(value) => setValue("terrain", value)}
          />
          <p className="text-xs text-muted-foreground">{copy.generate.terrain.help}</p>
        </div>

        <div className="space-y-2">
          <ChoiceGroup
            label={copy.generate.pathWidth.label}
            options={PATH_WIDTHS}
            value={minPathWidth}
            optionLabel={copy.generate.pathWidth.options}
            onChange={(value) => setValue("min_path_width_m", value)}
          />
          <p className="text-xs text-muted-foreground">{copy.generate.pathWidth.help}</p>
          {minPathWidth > 0 ? (
            <p className="text-xs text-amber-700 dark:text-amber-400">
              {copy.generate.pathWidth.strictNote}
            </p>
          ) : null}
          <div className="flex items-center gap-2">
            <Controller
              control={control}
              name="avoid_soft_surfaces"
              render={({ field }) => (
                <Switch
                  id="avoid-soft-switch"
                  checked={field.value}
                  onCheckedChange={(checked) => field.onChange(checked)}
                />
              )}
            />
            <Label htmlFor="avoid-soft-switch" className="text-sm font-normal">
              {copy.generate.pathWidth.avoidSoftLabel}
            </Label>
          </div>
        </div>

        <div className="space-y-2">
          <ChoiceGroup
            label={copy.generate.straightness.label}
            options={STRAIGHTNESS_LEVELS}
            value={straightness}
            optionLabel={(value) => copy.generate.straightness.options[value]}
            onChange={(value) => setValue("straightness", value)}
          />
          <p className="text-xs text-muted-foreground">
            {copy.generate.straightness.help}
            {straightness >= 2 ? ` ${copy.generate.straightness.slowNote}` : ""}
          </p>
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
