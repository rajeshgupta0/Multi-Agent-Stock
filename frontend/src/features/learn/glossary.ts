export interface GlossaryTerm {
  id: string
  term: string
  short: string
  body: string
  example?: string
}

/** Plain-language explanations. They describe what each measure is, never what to do. */
export const GLOSSARY: GlossaryTerm[] = [
  {
    id: 'ohlcv',
    term: 'OHLCV',
    short: 'Open, High, Low, Close, Volume',
    body: 'The five numbers recorded for each trading day: the first traded price (open), the highest and lowest prices, the last traded price (close), and how many shares changed hands (volume). Every chart in StockSage is built from these daily records.',
  },
  {
    id: 'sma',
    term: 'SMA',
    short: 'Simple moving average',
    body: 'The plain average of the last N closing prices, recalculated every day. A 50-day SMA averages the last 50 closes. It smooths day-to-day noise so the general direction of past prices is easier to see. It needs at least N valid closes; otherwise StockSage shows “Not available”.',
    example: 'Closes 10, 11, 12 → 3-day SMA = (10 + 11 + 12) ÷ 3 = 11.',
  },
  {
    id: 'ema',
    term: 'EMA',
    short: 'Exponential moving average',
    body: 'An average like the SMA, but recent closes count more than older ones, so it reacts faster to recent price changes. The weight given to the newest close is 2 ÷ (N + 1).',
  },
  {
    id: 'rsi',
    term: 'RSI',
    short: 'Relative Strength Index (0–100)',
    body: 'Compares the size of recent up-days with recent down-days over a window (usually 14 days). Values near 100 mean most recent moves were up; values near 0 mean most were down. Readings above 70 or below 30 are conventionally labelled “overbought” or “oversold”; these labels describe the past and do not predict what happens next.',
  },
  {
    id: 'macd',
    term: 'MACD',
    short: 'Moving Average Convergence Divergence',
    body: 'The difference between a fast EMA (12 days) and a slow EMA (26 days) of the close. A 9-day EMA of that difference is the “signal line”, and the gap between the two is the histogram. It summarises how short-term price momentum has compared with longer-term momentum.',
  },
  {
    id: 'volatility',
    term: 'Volatility',
    short: 'How much daily returns varied',
    body: 'The standard deviation of daily returns, scaled to a year (multiplied by √252). Higher volatility means prices moved up and down more widely over the period measured. It is a description of past variability, not a forecast.',
  },
  {
    id: 'drawdown',
    term: 'Drawdown',
    short: 'Fall from a previous peak',
    body: 'How far the price was below its highest earlier close, as a percentage. The maximum drawdown is the largest such fall in the period, between a peak date and a later trough date. A value of −40% means the price at the trough was 40% below the earlier peak.',
  },
  {
    id: 'pe',
    term: 'P/E ratio',
    short: 'Price-to-earnings',
    body: 'The share price divided by earnings per share over the last reported year (or trailing four quarters). It shows how many currency units investors paid for one unit of the company’s reported earnings. It is not available when earnings are zero or negative.',
  },
  {
    id: 'pb',
    term: 'P/B ratio',
    short: 'Price-to-book',
    body: 'The share price divided by book value (shareholders’ equity) per share from the latest balance sheet. It compares the market price with the accounting value of the company’s net assets.',
  },
  {
    id: 'roe',
    term: 'ROE',
    short: 'Return on equity',
    body: 'Net income divided by shareholders’ equity, as a percentage. It shows how much profit the company reported for each unit of equity on its balance sheet.',
  },
  {
    id: 'var',
    term: 'VaR',
    short: 'Value at Risk',
    body: 'A historical-simulation measure: at 95% confidence, the 1-day VaR is the daily loss that was exceeded on only 5% of days in the period. If 1-day VaR is 3%, then on 95% of past days the price fell by less than 3% (or rose). It describes past days only.',
  },
  {
    id: 'sentiment',
    term: 'Sentiment',
    short: 'Tone of news coverage',
    body: 'Each article is classified as positive, negative or neutral in tone by a financial language model (FinBERT). The sentiment score summarises the mix across articles from −1 (all negative) to +1 (all positive). It reflects how the news was written, not whether the news is accurate or what the price will do.',
  },
]
