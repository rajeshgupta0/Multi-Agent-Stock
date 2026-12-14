import { DISCLAIMER } from './constants'

it('uses the exact disclaimer wording from CLAUDE.md', () => {
  expect(DISCLAIMER).toBe('For research and educational purposes only. Not investment advice.')
})
