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
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Slider } from "@/components/ui/slider"
import { Switch } from "@/components/ui/switch"
import { copy } from "@/lib/copy"
import type { GenerateFormValues } from "../schema"

interface AdvancedOptionsSectionProps {
  control: Control<GenerateFormValues>
  register: UseFormRegister<GenerateFormValues>
  watch: UseFormWatch<GenerateFormValues>
  setValue: UseFormSetValue<GenerateFormValues>
  errors: FieldErrors<GenerateFormValues>
  country: string
  onCountryChange: (value: string) => void
}

export function AdvancedOptionsSection({
  control,
  register,
  watch,
  setValue,
  errors,
  country,
  onCountryChange,
}: AdvancedOptionsSectionProps) {
  const [isOpen, setIsOpen] = useState(false)
  const minKm = watch("min_km")
  const maxKm = watch("max_km")

  return (
    <div className="rounded-lg border">
      <button
        type="button"
        aria-expanded={isOpen}
        onClick={() => setIsOpen((prev) => !prev)}
        className="flex w-full items-center justify-between px-3 py-2.5 text-sm font-medium text-muted-foreground transition-colors hover:text-foreground"
      >
        <span>{copy.generate.advanced.toggle}</span>
        {isOpen ? (
          <ChevronDown className="size-4" />
        ) : (
          <ChevronRight className="size-4" />
        )}
      </button>

      {isOpen && (
        <div className="space-y-4 border-t p-4">
          <div className="space-y-2.5">
            <div className="flex items-center justify-between">
              <Label>{copy.generate.advanced.rangeSliderLabel}</Label>
              <span className="font-mono text-xs text-muted-foreground">
                {minKm.toFixed(1)} – {maxKm.toFixed(1)} km
              </span>
            </div>
            <Slider
              min={3}
              max={50}
              step={0.5}
              value={[minKm, maxKm]}
              aria-label={copy.generate.advanced.rangeSliderLabel}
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
                  {copy.generate.advanced.minKmLabel}
                </Label>
                <Input
                  id="min-km-input"
                  type="number"
                  step={0.1}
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
                  {copy.generate.advanced.maxKmLabel}
                </Label>
                <Input
                  id="max-km-input"
                  type="number"
                  step={0.1}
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

          <div className="grid gap-4 sm:grid-cols-3">
            <div className="space-y-1">
              <Label htmlFor="steps-input" className="text-xs">
                {copy.generate.advanced.stepsLabel}
              </Label>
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

            <div className="space-y-1">
              <Label htmlFor="variants-input" className="text-xs">
                {copy.generate.advanced.variantsLabel}
              </Label>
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

            <div className="space-y-1">
              <Label htmlFor="start-country-input" className="text-xs">
                {copy.generate.advanced.countryLabel}
              </Label>
              <Input
                id="start-country-input"
                placeholder={copy.generate.advanced.countryPlaceholder}
                maxLength={2}
                value={country}
                onChange={(e) => onCountryChange(e.target.value)}
              />
            </div>
          </div>

          <div className="grid gap-4 sm:grid-cols-3">
            <div className="space-y-1">
              <Label htmlFor="tolerance-input" className="text-xs">
                {copy.generate.advanced.toleranceLabel}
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
                {copy.generate.advanced.minReachLabel}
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
                {copy.generate.advanced.radiusLabel}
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
                    placeholder={copy.generate.advanced.radiusPlaceholder}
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

          <div className="space-y-1 border-t pt-4">
            <div className="flex items-center justify-between gap-3">
              <Label htmlFor="use-learning-switch" className="text-xs">
                {copy.generate.advanced.useLearningLabel}
              </Label>
              <Controller
                control={control}
                name="use_learning"
                render={({ field }) => (
                  <Switch
                    id="use-learning-switch"
                    checked={field.value}
                    onCheckedChange={(checked) => field.onChange(checked)}
                  />
                )}
              />
            </div>
            <p className="text-xs text-muted-foreground">
              {copy.generate.advanced.useLearningHelp}
            </p>
          </div>
        </div>
      )}
    </div>
  )
}
