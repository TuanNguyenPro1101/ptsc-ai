import React from 'react'
import ReactDOM from 'react-dom/client'
import App from './App.tsx'
import './index.css'

const sentryDsn = String(import.meta.env.VITE_SENTRY_DSN || '').trim();
if (sentryDsn) {
  import('@sentry/react').then((Sentry) => {
    Sentry.init({
      dsn: sentryDsn,
      environment: String(import.meta.env.VITE_SENTRY_ENVIRONMENT || 'production'),
      tracesSampleRate: 0.1,
      replaysOnErrorSampleRate: 1.0,
    });
  });
}

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
)
