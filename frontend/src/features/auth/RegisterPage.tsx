import { zodResolver } from '@hookform/resolvers/zod'
import { useEffect, useRef, useState } from 'react'
import { useForm, useWatch } from 'react-hook-form'
import { Link, useNavigate } from 'react-router-dom'

import { login, register as registerAccount } from '@/api/auth'
import { ApiError } from '@/api/client'
import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { PasswordField, TextField } from '@/components/ui/Field'
import { toast } from '@/store/toast'

import { serverErrorMessage } from '@/lib/errors'

import { AuthCard } from './AuthCard'
import { PasswordStrengthHint } from './PasswordStrengthHint'
import { registerSchema, type RegisterFormInput, type RegisterFormValues } from './schemas'

export function RegisterPage() {
  const navigate = useNavigate()
  const [serverError, setServerError] = useState<string | null>(null)
  const bannerRef = useRef<HTMLDivElement>(null)

  const {
    register,
    handleSubmit,
    control,
    setFocus,
    formState: { errors, isSubmitting },
  } = useForm<RegisterFormInput, unknown, RegisterFormValues>({
    resolver: zodResolver(registerSchema),
    mode: 'onTouched',
    defaultValues: { email: '', password: '', confirmPassword: '', fullName: '' },
  })
  const password = useWatch({ control, name: 'password' })

  useEffect(() => {
    setFocus('email')
  }, [setFocus])

  useEffect(() => {
    if (serverError) bannerRef.current?.focus()
  }, [serverError])

  const onSubmit = async (values: RegisterFormValues) => {
    setServerError(null)
    try {
      await registerAccount({
        email: values.email,
        password: values.password,
        full_name: values.fullName || null,
      })
    } catch (error) {
      setServerError(
        error instanceof ApiError && error.code === 'EMAIL_TAKEN'
          ? 'An account with this email already exists'
          : serverErrorMessage(error, 'Registration failed. Please try again.'),
      )
      return
    }
    try {
      await login(values.email, values.password)
      toast.success('Welcome to StockSage! Your account is ready.')
      navigate('/workspace', { replace: true })
    } catch {
      // Account exists but auto-login failed (e.g. rate limit): send them to sign in.
      toast.info('Your account was created. Please sign in.')
      navigate('/login', { replace: true, state: { email: values.email } })
    }
  }

  return (
    <AuthCard
      title="Create your account"
      footer={
        <>
          Already have an account?{' '}
          <Link
            to="/login"
            className="font-medium text-brand-700 hover:underline dark:text-brand-50"
          >
            Sign in
          </Link>
        </>
      }
    >
      <form
        noValidate
        onSubmit={handleSubmit(onSubmit)}
        className="space-y-4"
        aria-label="Create account"
      >
        {serverError && <Alert ref={bannerRef}>{serverError}</Alert>}
        <TextField
          label="Email"
          type="email"
          autoComplete="email"
          inputMode="email"
          error={errors.email?.message}
          {...register('email')}
        />
        <TextField
          label="Full name"
          optional
          autoComplete="name"
          error={errors.fullName?.message}
          {...register('fullName')}
        />
        <PasswordField
          label="Password"
          autoComplete="new-password"
          error={errors.password?.message}
          hint={<PasswordStrengthHint password={password} />}
          {...register('password')}
        />
        <PasswordField
          label="Confirm password"
          autoComplete="new-password"
          error={errors.confirmPassword?.message}
          {...register('confirmPassword')}
        />
        <Button type="submit" loading={isSubmitting} className="w-full">
          {isSubmitting ? 'Creating account…' : 'Create account'}
        </Button>
      </form>
    </AuthCard>
  )
}
