import { z } from "zod"
import { copy } from "@/lib/copy"

/** Minimum path widths the form offers, in metres; 0 means any path. */
export const PATH_WIDTHS = [0, 1.5, 2, 3] as const
/** How strongly the planner avoids turns: 0 ignores them, 3 prefers the smoothest loop. */
export const STRAIGHTNESS_LEVELS = [0, 1, 2, 3] as const

export const startPointSchema = z.object({
  lat: z.number().min(-90).max(90),
  lon: z.number().min(-180).max(180),
  label: z.string().min(1),
  country_code: z.string().nullable().optional(),
})

export const generateFormSchema = z
  .object({
    start: startPointSchema.nullable().refine((value) => value !== null, {
      message: copy.generate.validation.startRequired,
    }),
    min_km: z
      .number()
      .min(3, copy.generate.validation.minDistance)
      .max(50, copy.generate.validation.maxDistance),
    max_km: z
      .number()
      .min(3, copy.generate.validation.minDistance)
      .max(50, copy.generate.validation.maxDistance),
    steps: z.number().int().min(1).max(5),
    profiles: z
      .array(z.enum(["nature", "mixed", "far"]))
      .min(1, copy.generate.validation.profilesRequired),
    variants: z.number().int().min(1).max(3),
    tolerance: z
      .number()
      .min(0.01, copy.generate.validation.toleranceMin)
      .max(0.5, copy.generate.validation.toleranceMax),
    min_reach_ratio: z
      .number()
      .min(0, copy.generate.validation.reachMin)
      .max(0.5, copy.generate.validation.reachMax),
    radius_m: z
      .number()
      .int()
      .min(1000, copy.generate.validation.radiusMin)
      .max(50000, copy.generate.validation.radiusMax)
      .nullable(),
    use_learning: z.boolean(),
    terrain: z.enum(["any", "flat", "hilly"]),
    min_path_width_m: z.number().min(0).max(6),
    avoid_soft_surfaces: z.boolean(),
    straightness: z.number().int().min(0).max(3),
  })
  .refine((data) => data.max_km >= data.min_km, {
    message: copy.generate.validation.maxGteMin,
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
  use_learning: true,
  terrain: "any",
  min_path_width_m: 0,
  avoid_soft_surfaces: false,
  straightness: 1,
}
