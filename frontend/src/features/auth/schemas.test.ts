import { changePasswordSchema, loginSchema, passwordStrength, registerSchema } from './schemas'

const valid = {
  email: 'Alice@Example.com ',
  password: 'correct-horse-42',
  confirmPassword: 'correct-horse-42',
  fullName: '  Alice  ',
}

function errorsOf(result: {
  success: boolean
  error?: { issues: { path: PropertyKey[]; message: string }[] }
}) {
  // First message per field (what the form shows).
  const out: Record<string, string> = {}
  for (const i of result.error?.issues ?? []) out[String(i.path[0])] ??= i.message
  return out
}

describe('registerSchema (mirrors backend rules)', () => {
  it('accepts a valid form and normalises email and name', () => {
    const result = registerSchema.safeParse(valid)
    expect(result.success).toBe(true)
    expect(result.data).toMatchObject({ email: 'alice@example.com', fullName: 'Alice' })
  })

  it.each([
    ['short1', 'at least 8'],
    ['x'.repeat(120) + '1234567890', 'at most 128'],
    ['onlyletters', 'digit'],
    ['1234567890', 'letter'],
  ])('rejects weak password %s', (password, fragment) => {
    const result = registerSchema.safeParse({ ...valid, password, confirmPassword: password })
    expect(errorsOf(result).password).toContain(fragment)
  })

  it('rejects password equal to the email (case-insensitive)', () => {
    const result = registerSchema.safeParse({
      ...valid,
      email: 'bob1@example.com',
      password: 'BOB1@example.com',
      confirmPassword: 'BOB1@example.com',
    })
    expect(errorsOf(result).password).toMatch(/same as your email/)
  })

  it('requires matching confirmation', () => {
    const result = registerSchema.safeParse({ ...valid, confirmPassword: 'different-1' })
    expect(errorsOf(result).confirmPassword).toBe('Passwords do not match')
  })

  it('validates email format and name length', () => {
    expect(errorsOf(registerSchema.safeParse({ ...valid, email: 'nope' })).email).toBe(
      'Enter a valid email address',
    )
    expect(
      errorsOf(registerSchema.safeParse({ ...valid, fullName: 'x'.repeat(201) })).fullName,
    ).toMatch(/at most 200/)
  })

  it('allows an empty optional name', () => {
    expect(registerSchema.safeParse({ ...valid, fullName: '' }).success).toBe(true)
  })
})

describe('loginSchema', () => {
  it('requires email and password', () => {
    const errors = errorsOf(loginSchema.safeParse({ email: '', password: '' }))
    expect(errors.email).toBe('Email is required')
    expect(errors.password).toBe('Password is required')
  })
})

describe('changePasswordSchema', () => {
  it('applies new-password rules and confirmation', () => {
    const errors = errorsOf(
      changePasswordSchema.safeParse({
        currentPassword: 'x',
        newPassword: 'weak',
        confirmPassword: 'other',
      }),
    )
    expect(errors.newPassword).toMatch(/at least 8/)
    expect(errors.confirmPassword).toBe('Passwords do not match')
  })
})

describe('passwordStrength', () => {
  it('reports missing requirements and grows with complexity', () => {
    expect(passwordStrength('abc')).toMatchObject({ score: 0, label: 'Too short' })
    expect(passwordStrength('abcdefgh').missing).toEqual(['a digit'])
    expect(passwordStrength('abcdefgh').score).toBeLessThanOrEqual(1)
    expect(passwordStrength('abcdefg1').missing).toEqual([])
    expect(passwordStrength('Correct-Horse-Battery-42').label).toBe('Strong')
  })
})
