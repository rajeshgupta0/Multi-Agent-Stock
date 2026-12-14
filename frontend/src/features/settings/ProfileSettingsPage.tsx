import { zodResolver } from '@hookform/resolvers/zod'
import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { useForm, useWatch } from 'react-hook-form'
import { useLocation, useNavigate } from 'react-router-dom'

import { changePassword, logout, updateMe } from '@/api/auth'
import { ApiError } from '@/api/client'
import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { PasswordField, TextField } from '@/components/ui/Field'
import { PasswordStrengthHint } from '@/features/auth/PasswordStrengthHint'
import {
  changePasswordSchema,
  profileSchema,
  type ChangePasswordValues,
  type ProfileValues,
} from '@/features/auth/schemas'
import { formatDateTime } from '@/lib/format'
import { useAuthStore } from '@/store/auth'
import { toast } from '@/store/toast'

const card =
  'rounded-xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6 dark:border-slate-800 dark:bg-slate-900'

function ProfileForm() {
  const user = useAuthStore((s) => s.user)
  const [error, setError] = useState<string | null>(null)
  const {
    register,
    handleSubmit,
    reset,
    formState: { errors, isSubmitting, isDirty },
  } = useForm<ProfileValues>({
    resolver: zodResolver(profileSchema),
    defaultValues: { fullName: user?.full_name ?? '' },
  })

  const onSubmit = async (values: ProfileValues) => {
    setError(null)
    try {
      const updated = await updateMe(values.fullName || null)
      reset({ fullName: updated.full_name ?? '' })
      toast.success('Profile updated')
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Could not update your profile.')
    }
  }

  return (
    <section aria-labelledby="profile-heading" className={card}>
      <h2 id="profile-heading" className="mb-4 text-lg font-semibold">
        Profile
      </h2>
      <dl className="mb-4 grid gap-1 text-sm sm:grid-cols-[8rem_1fr]">
        <dt className="text-slate-600 dark:text-slate-400">Email</dt>
        <dd className="break-all">{user?.email}</dd>
        <dt className="text-slate-600 dark:text-slate-400">Member since</dt>
        <dd>{formatDateTime(user?.created_at)}</dd>
      </dl>
      <form
        noValidate
        onSubmit={handleSubmit(onSubmit)}
        className="space-y-4"
        aria-label="Edit profile"
      >
        {error && <Alert>{error}</Alert>}
        <TextField
          label="Full name"
          optional
          autoComplete="name"
          error={errors.fullName?.message}
          {...register('fullName')}
        />
        <Button type="submit" loading={isSubmitting} disabled={!isDirty}>
          Save name
        </Button>
      </form>
    </section>
  )
}

function ChangePasswordForm() {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const location = useLocation()
  const sectionRef = useRef<HTMLElement>(null)
  const [error, setError] = useState<string | null>(null)
  const {
    register,
    handleSubmit,
    control,
    setError: setFieldError,
    setFocus,
    formState: { errors, isSubmitting },
  } = useForm<ChangePasswordValues>({
    resolver: zodResolver(changePasswordSchema),
    mode: 'onTouched',
    defaultValues: { currentPassword: '', newPassword: '', confirmPassword: '' },
  })

  const newPassword = useWatch({ control, name: 'newPassword' })

  useEffect(() => {
    if (location.hash === '#change-password') {
      sectionRef.current?.scrollIntoView({ block: 'start' })
      setFocus('currentPassword')
    }
  }, [location.hash, setFocus])

  const onSubmit = async (values: ChangePasswordValues) => {
    setError(null)
    try {
      await changePassword(values.currentPassword, values.newPassword)
    } catch (e) {
      if (e instanceof ApiError && e.code === 'INVALID_CURRENT_PASSWORD') {
        setFieldError('currentPassword', { message: e.message }, { shouldFocus: true })
      } else {
        setError(e instanceof ApiError ? e.message : 'Could not change your password.')
      }
      return
    }
    // Every session (including this one's refresh token) was revoked by the server.
    await logout().catch(() => undefined)
    queryClient.clear()
    toast.success('Password changed. Please sign in with your new password.')
    navigate('/login', { replace: true })
  }

  return (
    <section
      ref={sectionRef}
      id="change-password"
      aria-labelledby="password-heading"
      className={card}
    >
      <h2 id="password-heading" className="mb-1 text-lg font-semibold">
        Change password
      </h2>
      <p className="mb-4 text-sm text-slate-600 dark:text-slate-400">
        You will be signed out everywhere and asked to sign in again.
      </p>
      <form
        noValidate
        onSubmit={handleSubmit(onSubmit)}
        className="space-y-4"
        aria-label="Change password"
      >
        {error && <Alert>{error}</Alert>}
        <PasswordField
          label="Current password"
          autoComplete="current-password"
          error={errors.currentPassword?.message}
          {...register('currentPassword')}
        />
        <PasswordField
          label="New password"
          autoComplete="new-password"
          error={errors.newPassword?.message}
          hint={<PasswordStrengthHint password={newPassword} />}
          {...register('newPassword')}
        />
        <PasswordField
          label="Confirm new password"
          autoComplete="new-password"
          error={errors.confirmPassword?.message}
          {...register('confirmPassword')}
        />
        <Button type="submit" loading={isSubmitting}>
          Change password
        </Button>
      </form>
    </section>
  )
}

export function ProfileSettingsPage() {
  return (
    <div className="space-y-6">
      <ProfileForm />
      <ChangePasswordForm />
    </div>
  )
}
