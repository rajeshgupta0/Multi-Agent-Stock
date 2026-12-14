import { z } from 'zod'

/** Mirrors backend/app/schemas/auth.py. Keep the two in sync. */
export const PASSWORD_MIN = 8
export const PASSWORD_MAX = 128
export const FULL_NAME_MAX = 200

const HAS_LETTER = /\p{L}/u
const HAS_DIGIT = /\d/

export const emailSchema = z
  .string()
  .trim()
  .min(1, 'Email is required')
  .email('Enter a valid email address')
  .transform((v) => v.toLowerCase())

export const newPasswordSchema = z
  .string()
  .min(PASSWORD_MIN, `Password must be at least ${PASSWORD_MIN} characters`)
  .max(PASSWORD_MAX, `Password must be at most ${PASSWORD_MAX} characters`)
  .regex(HAS_LETTER, 'Password must contain at least one letter')
  .regex(HAS_DIGIT, 'Password must contain at least one digit')

export const registerSchema = z
  .object({
    email: emailSchema,
    password: newPasswordSchema,
    confirmPassword: z.string().min(1, 'Please confirm your password'),
    fullName: z
      .string()
      .trim()
      .max(FULL_NAME_MAX, `Name must be at most ${FULL_NAME_MAX} characters`),
  })
  .superRefine((data, ctx) => {
    if (data.password.trim().toLowerCase() === data.email) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        path: ['password'],
        message: 'Password must not be the same as your email address',
      })
    }
    if (data.confirmPassword !== data.password) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        path: ['confirmPassword'],
        message: 'Passwords do not match',
      })
    }
  })

export type RegisterFormInput = z.input<typeof registerSchema>
export type RegisterFormValues = z.output<typeof registerSchema>

export const loginSchema = z.object({
  email: emailSchema,
  password: z.string().min(1, 'Password is required').max(PASSWORD_MAX),
})

export type LoginFormInput = z.input<typeof loginSchema>
export type LoginFormValues = z.output<typeof loginSchema>

export const changePasswordSchema = z
  .object({
    currentPassword: z.string().min(1, 'Current password is required'),
    newPassword: newPasswordSchema,
    confirmPassword: z.string().min(1, 'Please confirm your new password'),
  })
  .refine((d) => d.newPassword === d.confirmPassword, {
    path: ['confirmPassword'],
    message: 'Passwords do not match',
  })

export type ChangePasswordValues = z.infer<typeof changePasswordSchema>

export const profileSchema = z.object({
  fullName: z
    .string()
    .trim()
    .max(FULL_NAME_MAX, `Name must be at most ${FULL_NAME_MAX} characters`),
})

export type ProfileValues = z.infer<typeof profileSchema>

// ------------------------------------------------------------------ strength hint

export interface PasswordStrength {
  score: 0 | 1 | 2 | 3 | 4
  label: 'Too short' | 'Weak' | 'Fair' | 'Good' | 'Strong'
  /** Backend requirements not met yet (these block submission). */
  missing: string[]
}

/** A hint only: the requirements in `missing` are what the backend enforces. */
export function passwordStrength(password: string): PasswordStrength {
  const missing: string[] = []
  if (password.length < PASSWORD_MIN) missing.push(`at least ${PASSWORD_MIN} characters`)
  if (!HAS_LETTER.test(password)) missing.push('a letter')
  if (!HAS_DIGIT.test(password)) missing.push('a digit')
  if (password.length < PASSWORD_MIN) return { score: 0, label: 'Too short', missing }

  let points = 0
  if (password.length >= 12) points++
  if (password.length >= 16) points++
  if (/[a-z]/.test(password) && /[A-Z]/.test(password)) points++
  if (/[^\p{L}\d]/u.test(password)) points++
  if (missing.length > 0) points = Math.min(points, 1)

  const score = Math.min(4, Math.max(1, points)) as PasswordStrength['score']
  const labels = ['Too short', 'Weak', 'Fair', 'Good', 'Strong'] as const
  return { score, label: labels[score], missing }
}
