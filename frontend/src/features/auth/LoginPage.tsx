import { zodResolver } from '@hookform/resolvers/zod'
import { useEffect, useRef, useState } from 'react'
import { useForm } from 'react-hook-form'
import { Link, useLocation, useNavigate } from 'react-router-dom'

import { login } from '@/api/auth'
import { ApiError } from '@/api/client'
import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { PasswordField, TextField } from '@/components/ui/Field'

import { serverErrorMessage } from '@/lib/errors'

import { AuthCard } from './AuthCard'
import { loginSchema, type LoginFormInput, type LoginFormValues } from './schemas'

interface LocationState {
  from?: string
  email?: string
}

export function LoginPage() {
  const navigate = useNavigate()
  const location = useLocation()
  const state = (location.state ?? {}) as LocationState
  const [serverError, setServerError] = useState<string | null>(null)
  const bannerRef = useRef<HTMLDivElement>(null)

  const {
    register,
    handleSubmit,
    setFocus,
    formState: { errors, isSubmitting },
  } = useForm<LoginFormInput, unknown, LoginFormValues>({
    resolver: zodResolver(loginSchema),
    defaultValues: { email: state.email ?? '', password: '' },
  })

  useEffect(() => {
    setFocus(state.email ? 'password' : 'email')
  }, [setFocus, state.email])

  useEffect(() => {
    if (serverError) bannerRef.current?.focus()
  }, [serverError])

  const onSubmit = async (values: LoginFormValues) => {
    setServerError(null)
    try {
      await login(values.email, values.password)
      navigate(state.from && state.from.startsWith('/') ? state.from : '/workspace', {
        replace: true,
      })
    } catch (error) {
      if (error instanceof ApiError && error.code === 'INVALID_CREDENTIALS') {
        setServerError('Incorrect email or password')
      } else {
        setServerError(serverErrorMessage(error, 'Sign-in failed. Please try again.'))
      }
    }
  }

  return (
    <AuthCard
      title="Sign in to StockSage"
      footer={
        <>
          New to StockSage?{' '}
          <Link
            to="/register"
            className="font-medium text-brand-700 hover:underline dark:text-brand-50"
          >
            Create an account
          </Link>
        </>
      }
    >
      <form noValidate onSubmit={handleSubmit(onSubmit)} className="space-y-4" aria-label="Sign in">
        {serverError && <Alert ref={bannerRef}>{serverError}</Alert>}
        <TextField
          label="Email"
          type="email"
          autoComplete="email"
          inputMode="email"
          error={errors.email?.message}
          {...register('email')}
        />
        <PasswordField
          label="Password"
          autoComplete="current-password"
          error={errors.password?.message}
          {...register('password')}
        />
        <Button type="submit" loading={isSubmitting} className="w-full">
          {isSubmitting ? 'Signing in…' : 'Sign in'}
        </Button>
      </form>
    </AuthCard>
  )
}
