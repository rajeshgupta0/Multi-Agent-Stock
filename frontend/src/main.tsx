import './index.css'

import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'

import { applyTheme, useThemeStore } from '@/store/theme'

import { App } from './App'

applyTheme(useThemeStore.getState().theme)

const container = document.getElementById('root')
if (!container) throw new Error('Root element #root not found')

createRoot(container).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
