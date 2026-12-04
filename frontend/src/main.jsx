import React from 'react'
import ReactDOM from 'react-dom/client'
import App from './App'
import './styles.css'
import { setupZoom } from './zoom'

setupZoom()

ReactDOM.createRoot(document.getElementById('root')).render(<App />)
