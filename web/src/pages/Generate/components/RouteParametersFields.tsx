import { ChevronDown, ChevronRight } from "lucide-react"
import { useState } from "react"
import {
  Controller,
  type Control,
  type FieldErrors,
  type UseFormRegister,
  type UseFormSetValue,
  type UseFormWatch,
} from "react-hook-form"
import { PROFILE_COLORS, PROFILE_LABELS } from "@/components/map"
import { Checkbox } from "@/components/ui/checkbox"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Slider } from "@/components/ui/slider"
import { ALL_PROFILES, type RouteProfile } from "@/stores/ui"
import type { GenerateFormValues } from "../schema"

interface RouteParametersFieldsProps {
  control: Control<GenerateFormValues>
  register: UseFormRegister<GenerateFormValues>
  watch: UseFormWatch<GenerateFormValues>
  setValue: UseFormSetValue<GenerateFormValues>
  errors: FieldErrors<GenerateFormValues>
}

export function RouteParametersFields({
  control,
  register,
  watch,
  setValue,
  errors,
}: RouteParametersFieldsProps) {
  const [showAdvanced, setShowAdvanced] = useState(false)
  const minKm = watch("min_km")
  const maxKm = watch("max_km")
  const selectedProfiles = watch("profiles")

  const toggleProfile = (profile: RouteProfile, checked: boolean) => {
    const next = checked
      ? Array.from(new Set([...selectedProfiles, profile]))
      : selectedProfiles.filter((item) => item !== profile)
    setValue("profiles", next, { shouldValidate: true })
  }

  return (
    <div className="space-y-5">
      <div className="space-y-2.5">
        <div className="flex items-center justify-between">
          <Label>Distance range (km)</Label>
          <span className="font-mono text-xs text-muted-foreground">
            {minKm.toFixed(1)} – {maxKm.toFixed(1)} km
          </span>
        </div>
        <Slider
          min={3}
          max={50}
          step={0.5}
          value={[minKm, maxKm]}
          aria-label="Distance range in kilometers"
          onValueChange={(val) => {
            if (Array.isArray(val) && val.length >= 2) {
              const [lo, hi] = val
              setValue("min_km", Math.min(lo, hi), { shouldValidate: true })
              setValue("max_km", Math.max(lo, hi), { shouldValidate: true })
            }
          }}
        />
        <div className="grid grid-cols-2 gap-3">
          <div className="space-y-1">
            <Label htmlFor="min-km-input" className="text-xs text-muted-foreground">
              Min (km)
            </Label>
            <Input
              id="min-km-input"
              type="number"
              step={0.5}
              min={3}
              max={50}
              {...register("min_km", { valueAsNumber: true })}
            />
            {errors.min_km && (
              <p className="text-xs text-destructive">{errors.min_km.message}</p>
            )}
          </div>
          <div className="space-y-1">
            <Label htmlFor="max-km-input" className="text-xs text-muted-foreground">
              Max (km)
            </Label>
            <Input
              id="max-km-input"
              type="number"
              step={0.5}
              min={3}
              max={50}
              {...register("max_km", { valueAsNumber: true })}
            />
            {errors.max_km && (
              <p className="text-xs text-destructive">{errors.max_km.message}</p>
            )}
          </div>
        </div>
      </div>

      <div className="grid gap-4 sm:grid-cols-2">
        <div className="space-y-1.5">
          <Label htmlFor="steps-input">Distance steps (1–5)</Label>
          <Input
            id="steps-input"
            type="number"
            min={1}
            max={5}
            {...register("steps", { valueAsNumber: true })}
          />
          {errors.steps && (
            <p className="text-xs text-destructive">{errors.steps.message}</p>
          )}
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="variants-input">Variants per step (1–3)</Label>
          <Input
            id="variants-input"
            type="number"
            min={1}
            max={3}
            {...register("variants", { valueAsNumber: true })}
          />
          {errors.variants && (
            <p className="text-xs text-destructive">{errors.variants.message}</p>
          )}
        </div>
      </div>

      <div className="space-y-2">
        <Label>Route profiles</Label>
        <div className="flex flex-wrap gap-4">
          {ALL_PROFILES.map((profile) => {
            const checked = selectedProfiles.includes(profile)
            return (
              <label
                key={profile}
                className="flex cursor-pointer items-center gap-2 text-sm select-none"
              >
                <Checkbox
                  checked={checked}
                  onCheckedChange={(next) => toggleProfile(profile, Boolean(next))}
                />
                <span
                  className="inline-block size-2.5 rounded-full"
                  style={{ backgroundColor: PROFILE_COLORS[profile] }}
                />
                <span>{PROFILE_LABELS[profile]}</span>
              </label>
            )
          })}
        </div>
        {errors.profiles && (
          <p className="text-xs text-destructive">{errors.profiles.message}</p>
        )}
      </div>

      <div className="rounded-lg border">
        <button
          type="button"
          onClick={() => setShowAdvanced((prev) => !prev)}
          className="flex w-full items-center justify-between px-3 py-2 text-xs font-medium text-muted-foreground hover:text-foreground"
        >
          <span>Advanced routing options</span>
          {showAdvanced ? (
            <ChevronDown className="size-4" />
          ) : (
            <ChevronRight className="size-4" />
          )}
        </button>

        {showAdvanced && (
          <div className="grid gap-4 border-t p-3 sm:grid-cols-3">
            <div className="space-y-1">
              <Label htmlFor="tolerance-input" className="text-xs">
                Length tolerance
              </Label>
              <Input
                id="tolerance-input"
                type="number"
                step={0.01}
                min={0.01}
                max={0.5}
                {...register("tolerance", { valueAsNumber: true })}
              />
              {errors.tolerance && (
                <p className="text-xs text-destructive">{errors.tolerance.message}</p>
              )}
            </div>

            <div className="space-y-1">
              <Label htmlFor="min-reach-input" className="text-xs">
                Min reach ratio
              </Label>
              <Input
                id="min-reach-input"
                type="number"
                step={0.01}
                min={0}
                max={0.5}
                {...register("min_reach_ratio", { valueAsNumber: true })}
              />
              {errors.min_reach_ratio && (
                <p className="text-xs text-destructive">
                  {errors.min_reach_ratio.message}
                </p>
              )}
            </div>

            <div className="space-y-1">
              <Label htmlFor="radius-input" className="text-xs">
                Map radius (m, optional)
              </Label>
              <Controller
                control={control}
                name="radius_m"
                render={({ field }) => (
                  <Input
                    id="radius-input"
                    type="number"
                    min={1000}
                    max={50000}
                    placeholder="Auto"
                    value={field.value ?? ""}
                    onChange={(e) => {
                      const raw = e.target.value.trim()
                      field.onChange(raw === "" ? null : Number(raw))
                    }}
                  />
                )}
              />
              {errors.radius_m && (
                <p className="text-xs text-destructive">{errors.radius_m.message}</p>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
