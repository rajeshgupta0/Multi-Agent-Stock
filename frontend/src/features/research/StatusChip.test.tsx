import { render, screen } from '@testing-library/react'

import { StatusChip } from './StatusChip'

test.each([
  ['queued', 'Pending'],
  ['running', 'In Progress'],
  ['completed', 'Completed'],
  ['partial', 'Partial'],
  ['failed', 'Failed'],
] as const)('%s is shown as %s', (status, label) => {
  render(<StatusChip status={status} />)
  expect(screen.getByText(label)).toBeInTheDocument()
})
