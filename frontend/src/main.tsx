import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { fetchRecords, fetchTotals } from './api'
import App from './App'
import './styles.css'

createRoot(document.getElementById('root')!).render(
  <StrictMode><App initialRecords={fetchRecords()} initialTotals={fetchTotals()} /></StrictMode>,
)
