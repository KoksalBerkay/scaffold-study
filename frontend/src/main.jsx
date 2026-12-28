import React from 'react'
import ReactDOM from 'react-dom/client'
import App from './App'
import './styles.css'
import { setupZoom } from './zoom'
import { setupIndent } from './indent'
import { setupDrop } from './drop'

setupZoom()
setupIndent()
setupDrop()

ReactDOM.createRoot(document.getElementById('root')).render(<App />)
