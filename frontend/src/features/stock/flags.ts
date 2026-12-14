/** Plain-language explanations of validation flags (see docs/calculations.md). */
export const FLAG_EXPLANATIONS: Record<string, string> = {
  missing_close:
    'No closing price for this day. The day is left out of calculations; nothing is filled in.',
  missing_open: 'No opening price for this day (kept, not filled in).',
  missing_high: 'No daily high for this day (kept, not filled in).',
  missing_low: 'No daily low for this day (kept, not filled in).',
  missing_volume: 'No trading volume reported for this day.',
  duplicate_conflict:
    'The provider sent conflicting rows for this date; the most recently retrieved one is shown.',
  inconsistent_ohlc:
    'Prices do not line up (e.g. high below low, or open/close outside the day’s range by more than 0.5%).',
  non_positive_price: 'A price of zero or below was reported. The day is left out of calculations.',
  negative_volume: 'A negative volume was reported; it was removed.',
  extreme_move:
    'The close moved more than 40% from the previous close. This can be a stock split or a data error; check before relying on it.',
}

export function explainFlag(flag: string): string {
  return FLAG_EXPLANATIONS[flag] ?? flag.replaceAll('_', ' ')
}

export const STATEMENT_FLAG_EXPLANATIONS: Record<string, string> = {
  balance_identity_mismatch: 'Assets differ from liabilities + equity by more than 1%.',
  balance_identity_unchecked:
    'Assets, liabilities or equity missing, so the balance check could not run.',
  reported_currency_differs_from_trading_currency:
    'Statement values are in a different currency from the share price.',
  reported_currency_unknown: 'The provider did not say which currency the statement is in.',
  mixed_reported_currencies: 'Periods are reported in different currencies.',
}

export function explainStatementFlag(flag: string): string {
  if (flag.startsWith('sign_anomaly:')) {
    return `Unexpected sign for ${flag.slice('sign_anomaly:'.length).replaceAll('_', ' ')}.`
  }
  if (flag.startsWith('sign_flipped:')) {
    return `${flag.slice('sign_flipped:'.length).replaceAll('_', ' ')} was reported as a positive payment and shown as an outflow (negative).`
  }
  return STATEMENT_FLAG_EXPLANATIONS[flag] ?? flag.replaceAll('_', ' ')
}
