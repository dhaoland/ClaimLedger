import { Moon, Sun } from 'lucide-react'
import { useEffect, useState } from 'react'

type Theme = 'light' | 'dark'
const storageKey = 'claimledger-theme'

function initialTheme(): Theme {
  const stored = localStorage.getItem(storageKey)
  if (stored === 'light' || stored === 'dark') return stored
  return matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
}

export function ThemeToggle() {
  const [theme, setTheme] = useState<Theme>(initialTheme)
  useEffect(() => {
    document.documentElement.dataset.theme = theme
    document.querySelector('meta[name="theme-color"]')?.setAttribute('content', theme === 'dark' ? '#0b0c0e' : '#f6f6f3')
  }, [theme])
  const next = theme === 'dark' ? 'light' : 'dark'
  return <button type="button" className="icon-button" aria-label={next === 'dark' ? '切换到深色主题' : '切换到浅色主题'}
    title={next === 'dark' ? '深色主题' : '浅色主题'}
    onClick={() => { localStorage.setItem(storageKey, next); setTheme(next) }}>
    {theme === 'dark' ? <Sun size={16} /> : <Moon size={16} />}
  </button>
}
