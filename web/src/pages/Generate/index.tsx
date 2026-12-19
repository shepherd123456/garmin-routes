import { zodResolver } from "@hookform/resolvers/zod"
import { useState } from "react"
import { Controller, useForm } from "react-hook-form"
import { useNavigate } from "react-router"
import { toast } from "sonner"
import { HowItWorksStrip } from "@/components/HowItWorksStrip"
import { Button, Card, CardContent, CardDescription, CardHeader, CardTitle } from "@ui"
import { copy } from "@/lib/copy"
import { useCreateJobMutation } from "@/lib/queries"
import { useUiStore } from "@/stores/ui"
import { GuideDetails } from "./components/GuideDetails"
import { RoutesDetails } from "./components/RoutesDetails"
import { DataAvailabilityNotice } from "./components/DataAvailabilityNotice"
import { RouteParametersFields } from "./components/RouteParametersFields"
import { StartLocationPicker } from "./components/StartLocationPicker"
import { DEFAULT_GENERATE_VALUES, generateFormSchema, type GenerateFormValues } from "./schema"

export function GeneratePage() {
  const navigate = useNavigate()
  const createJob = useCreateJobMutation()
  const [country, setCountry] = useState("")
  const useLearningDefault = useUiStore((state) => state.useLearning)

  const {
    control,
    register,
    handleSubmit,
    watch,
    setValue,
    formState: { errors },
  } = useForm<GenerateFormValues>({
    resolver: zodResolver(generateFormSchema),
    defaultValues: {
      ...DEFAULT_GENERATE_VALUES,
      use_learning: useLearningDefault,
    },
  })

  const selectedStart = watch("start")

  const onSubmit = async (values: GenerateFormValues) => {
    if (!values.start) return
    try {
      const result = await createJob.mutateAsync({
        start: {
          lat: values.start.lat,
          lon: values.start.lon,
          label: values.start.label,
          country_code: values.start.country_code ?? null,
        },
        min_km: values.min_km,
        max_km: values.max_km,
        steps: values.steps,
        profiles: values.profiles,
        variants: values.variants,
        tolerance: values.tolerance,
        min_reach_ratio: values.min_reach_ratio,
        radius_m: values.radius_m,
        use_learning: values.use_learning,
        terrain: values.terrain,
        min_path_width_m: values.min_path_width_m,
        avoid_soft_surfaces: values.avoid_soft_surfaces,
        straightness: values.straightness,
      })
      void navigate(`/results/${result.job_id}`)
    } catch (err) {
      const message = err instanceof Error ? err.message : copy.generate.submitError
      toast.error(message)
    }
  }

  return (
    <div className="space-y-6">
      <Card>
        <HowItWorksStrip className="mx-4" />
        <CardHeader>
          <CardTitle>{copy.generate.title}</CardTitle>
          <CardDescription>{copy.generate.subtitle}</CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={handleSubmit(onSubmit)} className="space-y-6" noValidate>
            <Controller
              control={control}
              name="start"
              render={({ field }) => (
                <StartLocationPicker
                  value={field.value}
                  country={country}
                  error={errors.start?.message}
                  onChange={(nextStart) => setValue("start", nextStart, { shouldValidate: true })}
                />
              )}
            />

            <RouteParametersFields
              control={control}
              register={register}
              watch={watch}
              setValue={setValue}
              errors={errors}
              country={country}
              onCountryChange={setCountry}
            />

            <div className="space-y-3 border-t pt-4">
              <DataAvailabilityNotice countryCode={selectedStart?.country_code} />

              <div className="flex flex-col items-stretch gap-2 sm:items-end">
                <Button
                  type="submit"
                  disabled={!selectedStart || createJob.isPending}
                  aria-describedby={!selectedStart ? "submit-disabled-hint" : undefined}
                  className="h-12 w-full px-8 text-base font-semibold sm:w-auto"
                >
                  {createJob.isPending
                    ? copy.generate.submittingButton
                    : copy.generate.submitButton}
                </Button>
                {!selectedStart && (
                  <p id="submit-disabled-hint" className="text-xs text-muted-foreground">
                    {copy.generate.submitDisabledHint}
                  </p>
                )}
              </div>
            </div>
          </form>
        </CardContent>
      </Card>
      <RoutesDetails />
      <GuideDetails />
    </div>
  )
}

export default GeneratePage
