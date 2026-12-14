import {
  formatChange,
  formatMoney,
  formatPercent,
  formatPrice,
  formatQuantity,
  NOT_AVAILABLE,
} from './money'

describe('formatMoney — INR uses lakh / crore', () => {
  it.each([
    [999, '₹999.00'],
    [99_999.5, '₹99,999.50'],
    [1_00_000, '₹1.00 L'],
    [12_34_567, '₹12.35 L'],
    [1_00_00_000, '₹1.00 Cr'],
    [4_68_25_62_92_86_40, '₹4,68,256.29 Cr'],
    [-25_00_00_000, '-₹25.00 Cr'],
  ])('%d → %s', (value, expected) => {
    expect(formatMoney(value, 'INR')).toBe(expected)
  })
})

describe('formatMoney — USD uses million / billion', () => {
  it.each([
    [950, '$950.00'],
    [123_456.78, '$123,456.78'],
    [2_500_000, '$2.50M'],
    [20_158_000_000, '$20.16B'],
    [3_500_000_000_000, '$3.50T'],
    [-306_000_000, '-$306.00M'],
  ])('%d → %s', (value, expected) => {
    expect(formatMoney(value, 'USD')).toBe(expected)
  })
})

describe('missing values are explicit', () => {
  it.each([null, undefined, Number.NaN, Number.POSITIVE_INFINITY])('%s → Not available', (v) => {
    expect(formatMoney(v, 'INR')).toBe(NOT_AVAILABLE)
    expect(formatPrice(v, 'USD')).toBe(NOT_AVAILABLE)
    expect(formatQuantity(v, 'INR')).toBe(NOT_AVAILABLE)
    expect(formatPercent(v)).toBe(NOT_AVAILABLE)
  })
})

describe('prices, quantities, changes', () => {
  it('formats share prices with local grouping', () => {
    expect(formatPrice(1156, 'INR')).toBe('₹1,156.00')
    expect(formatPrice(123456.7, 'INR')).toBe('₹1,23,456.70')
    expect(formatPrice(351.190002, 'USD')).toBe('$351.19')
  })

  it('formats volumes and share counts', () => {
    expect(formatQuantity(7_394_170, 'INR')).toBe('73.94 L')
    expect(formatQuantity(4_15_00_00_000, 'INR')).toBe('415.00 Cr')
    expect(formatQuantity(38_396_200, 'USD')).toBe('38.40M')
    expect(formatQuantity(12_500, 'USD')).toBe('12.5K')
  })

  it('signs changes and percentages', () => {
    expect(formatChange(12.5, 'INR')).toBe('+₹12.50')
    expect(formatChange(-0.31, 'USD')).toBe('-$0.31')
    expect(formatPercent(0.4808)).toBe('+0.48%')
    expect(formatPercent(-1.5)).toBe('-1.50%')
  })

  it('falls back to a currency code for other currencies', () => {
    expect(formatPrice(10, 'EUR')).toBe('10.00 EUR')
  })
})
