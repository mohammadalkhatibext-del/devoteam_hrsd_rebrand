import './globals.css'
import './icons.css'
import Header from '@/components/layout/Header'

export const metadata = {
  title: 'Devoteam | AI Executive Office',
  description: 'Multi-agent AI assistant for executives and their teams',
}

export default function RootLayout({ children }) {
  return (
    <html lang="en" dir="ltr">
      <head>
        <link
          rel="stylesheet"
          href="https://unpkg.com/@fortawesome/fontawesome-free@6.5.1/css/all.min.css"
        />
      </head>
      <body>
        <div className="app-shell">
          <Header />
          <main style={{ flex: 1, display: 'flex', flexDirection: 'column', minHeight: 0 }}>
            {children}
          </main>
        </div>
      </body>
    </html>
  )
}
