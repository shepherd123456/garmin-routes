import { zodResolver } from "@hookform/resolvers/zod"
import { Controller, useForm } from "react-hook-form"
import { useNavigate } from "react-router"
import { toast } from "sonner"
import { Button } from "@/components/ui/button"
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import { useCreateJobMutation } from "@/lib/queries"
import { RouteParametersFields } from "./components/RouteParametersFields"
import { StartLocationPicker } from "./components/StartLocationPicker"
import {
  DEFAULT_GENERATE_VALUES,
  generateFormSchema,
  type GenerateFormValues,
} from "./schema"

export function GeneratePage() {
  const navigate = useNavigate()
  const createJob = useCreateJobMutation()

  const {
    control,
    register,
    handleSubmit,
    watch,
    setValue,
    formState: { errors },
  } = useForm<GenerateFormValues>({
    resolver: zodResolver(generateFormSchema),
    defaultValues: DEFAULT_GENERATE_VALUES,
  })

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
      })
      void navigate(`/results/${result.job_id}`)
    } catch (err) {
      const message =
        err instanceof Error ? err.message : "Failed to start route generation"
      toast.error(message)
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Generate Running Loops</CardTitle>
        <CardDescription>
          Choose a starting location, target distance range, and route profiles.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={handleSubmit(onSubmit)} className="space-y-6" noValidate>
          <Controller
            control={control}
            name="start"
            render={({ field }) => (
              <StartLocationPicker
                value={field.value}
                error={errors.start?.message}
                onChange={(nextStart) =>
                  setValue("start", nextStart, { shouldValidate: true })
                }
              />
            )}
          />

          <RouteParametersFields
            control={control}
            register={register}
            watch={watch}
            setValue={setValue}
            errors={errors}
          />

          <div className="flex justify-end">
            <Button type="submit" disabled={createJob.isPending}>
              {createJob.isPending ? "Starting job..." : "Generate Loops"}
            </Button>
          </div>
        </form>
      </CardContent>
    </Card>
  )
}

export default GeneratePage
