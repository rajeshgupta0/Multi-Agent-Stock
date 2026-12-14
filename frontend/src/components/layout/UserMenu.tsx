import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useId, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'

import { logout } from '@/api/auth'
import { useAuthStore } from '@/store/auth'
import { toast } from '@/store/toast'

const itemClass =
  'block w-full px-4 py-2 text-left text-sm text-slate-700 hover:bg-slate-100 focus:bg-slate-100 focus:outline-none dark:text-slate-200 dark:hover:bg-slate-700 dark:focus:bg-slate-700'

export function UserMenu() {
  const user = useAuthStore((s) => s.user)
  const [open, setOpen] = useState(false)
  const menuId = useId()
  const buttonRef = useRef<HTMLButtonElement>(null)
  const menuRef = useRef<HTMLDivElement>(null)
  const navigate = useNavigate()
  const queryClient = useQueryClient()

  useEffect(() => {
    if (!open) return
    menuRef.current?.querySelector<HTMLElement>('[role="menuitem"]')?.focus()
    const onClick = (e: MouseEvent) => {
      if (
        !menuRef.current?.contains(e.target as Node) &&
        !buttonRef.current?.contains(e.target as Node)
      ) {
        setOpen(false)
      }
    }
    document.addEventListener('mousedown', onClick)
    return () => document.removeEventListener('mousedown', onClick)
  }, [open])

  const close = (refocus = true) => {
    setOpen(false)
    if (refocus) buttonRef.current?.focus()
  }

  const onKeyDown = (e: React.KeyboardEvent) => {
    const items = Array.from(
      menuRef.current?.querySelectorAll<HTMLElement>('[role="menuitem"]') ?? [],
    )
    const index = items.indexOf(document.activeElement as HTMLElement)
    if (e.key === 'Escape') {
      e.preventDefault()
      close()
    } else if (e.key === 'ArrowDown') {
      e.preventDefault()
      items[(index + 1) % items.length]?.focus()
    } else if (e.key === 'ArrowUp') {
      e.preventDefault()
      items[(index - 1 + items.length) % items.length]?.focus()
    } else if (e.key === 'Tab') {
      close(false)
    }
  }

  const onLogout = async () => {
    close(false)
    try {
      await logout()
    } finally {
      queryClient.clear()
      toast.info('You have been signed out.')
      navigate('/login', { replace: true })
    }
  }

  const display = user?.full_name || user?.email || 'Account'
  const initial = display.trim().charAt(0).toUpperCase()

  return (
    <div className="relative">
      <button
        ref={buttonRef}
        type="button"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? menuId : undefined}
        onClick={() => setOpen((o) => !o)}
        className="flex items-center gap-2 rounded-full p-1 pr-2 text-sm hover:bg-slate-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 dark:hover:bg-slate-800"
      >
        <span
          aria-hidden="true"
          className="flex h-8 w-8 items-center justify-center rounded-full bg-brand-700 font-semibold text-white"
        >
          {initial}
        </span>
        <span className="hidden max-w-[12rem] truncate sm:inline">{display}</span>
        <span className="sr-only">Open user menu</span>
      </button>
      {open && (
        <div
          ref={menuRef}
          id={menuId}
          role="menu"
          aria-label="User menu"
          onKeyDown={onKeyDown}
          className="absolute right-0 z-40 mt-2 w-56 overflow-hidden rounded-md border border-slate-200 bg-white py-1 shadow-lg dark:border-slate-700 dark:bg-slate-800"
        >
          <p className="truncate border-b border-slate-100 px-4 py-2 text-xs text-slate-600 dark:border-slate-700 dark:text-slate-400">
            Signed in as <span className="font-medium">{user?.email}</span>
          </p>
          <Link
            role="menuitem"
            to="/settings/profile"
            className={itemClass}
            onClick={() => close(false)}
          >
            Profile
          </Link>
          <Link
            role="menuitem"
            to="/settings/profile#change-password"
            className={itemClass}
            onClick={() => close(false)}
          >
            Change password
          </Link>
          <button role="menuitem" type="button" className={itemClass} onClick={onLogout}>
            Log out
          </button>
        </div>
      )}
    </div>
  )
}
