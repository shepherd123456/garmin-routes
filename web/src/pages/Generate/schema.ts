import { z } from "zod"

export const startPointSchema = z.object({
  lat: z.number().min(-90).max(90),
  lon: z.number().min(-180).max(180),
  label: z.string().min(1),
  country_code: z.string().nullable().optional(),
})

export const generateFormSchema = z
  .object({
    start: startPointSchema
      .nullable()
      .refine((value) => value !== null, {
        message: "Search for a start address or click on the map",
      }),
    min_km: z.number().min(3, "Minimum distance is 3 km").max(50, "Maximum distance is 50 km"),
    max_km: z.number().min(3, "Minimum distance is 3 km").max(50, "Maximum distance is 50 km"),
    steps: z.number().int().min(1).max(5),
    profiles: z
      .array(z.enum(["nature", "mixed", "far"]))
      .min(1, "Select at least one route profile"),
    variants: z.number().int().min(1).max(3),
    tolerance: z.number().min(0.01, "Min 0.01").max(0.5, "Max 0.50"),
    min_reach_ratio: z.number().min(0, "Min 0").max(0.5, "Max 0.50"),
    radius_m: z.number().int().min(1000, "Min 1000 m").max(50000, "Max 50000 m").nullable(),
  })
  .refine((data) => data.max_km >= data.min_km, {
    message: "Max distance must be greater than or equal to min distance",
    path: ["max_km"],
  })

export type GenerateFormValues = z.infer<typeof generateFormSchema>
export type StartPointValue = z.infer<typeof startPointSchema>

export const DEFAULT_GENERATE_VALUES: GenerateFormValues = {
  start: null,
  min_km: 10,
  max_km: 15,
  steps: 3,
  profiles: ["nature", "mixed", "far"],
  variants: 2,
  tolerance: 0.07,
  min_reach_ratio: 0.12,
  radius_m: null,
}
