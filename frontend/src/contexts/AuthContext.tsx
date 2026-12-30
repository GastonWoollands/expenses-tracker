/**
 * Who is signed in (Firebase) and whether they may use Guita (our API).
 */

import React, { createContext, useCallback, useContext, useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { onAuthStateChange, formatAuthUser, signIn, logout } from '../firebase/auth'
import type { AuthUser } from '../firebase/auth'
import { ApiError, apiService } from '../services/api'
import type { Profile, WhatsAppStatus } from '../services/api'

type Access = 'loading' | 'signed_out' | 'granted' | 'not_invited' | 'error'

interface AuthContextType {
  user: AuthUser | null
  access: Access
  profile: Profile | null
  whatsApp: WhatsAppStatus | null
  setWhatsApp: (status: WhatsAppStatus) => void
  retry: () => void
  signIn: (email: string, password: string) => Promise<void>
  logout: () => Promise<void>
}

const AuthContext = createContext<AuthContextType | undefined>(undefined)

// eslint-disable-next-line react-refresh/only-export-components -- hook paired with AuthProvider
export const useAuth = (): AuthContextType => {
  const context = useContext(AuthContext)
  if (context === undefined) {
    throw new Error('useAuth must be used within an AuthProvider')
  }
  return context
}

export const AuthProvider: React.FC<{ children: ReactNode }> = ({ children }) => {
  const [user, setUser] = useState<AuthUser | null>(null)
  const [access, setAccess] = useState<Access>('loading')
  const [profile, setProfile] = useState<Profile | null>(null)
  const [whatsApp, setWhatsApp] = useState<WhatsAppStatus | null>(null)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => onAuthStateChange((current) => {
    // In the same update, so that no screen shows with the access of the previous user.
    setAccess(current ? 'loading' : 'signed_out')
    setProfile(null)
    setWhatsApp(null)
    setUser(current ? formatAuthUser(current) : null)
  }), [])

  useEffect(() => {
    if (!user) return
    let stale = false
    Promise.all([apiService.getProfile(), apiService.getWhatsAppStatus()])
      .then(([loadedProfile, status]) => {
        if (stale) return
        setProfile(loadedProfile)
        setWhatsApp(status)
        setAccess('granted')
      })
      .catch((error) => {
        if (stale) return
        const notInvited = error instanceof ApiError && error.message === 'not_invited'
        setAccess(notInvited ? 'not_invited' : 'error')
      })
    return () => { stale = true }
  }, [user, attempt])

  const retry = useCallback(() => {
    setAccess('loading')
    setAttempt((n) => n + 1)
  }, [])

  const handleSignIn = async (email: string, password: string) => {
    const { error } = await signIn(email, password)
    if (error) throw Object.assign(new Error(error.message), { code: error.code })
  }

  const handleLogout = async () => {
    const { error } = await logout()
    if (error) throw new Error(error.message)
  }

  return (
    <AuthContext.Provider
      value={{ user, access, profile, whatsApp, setWhatsApp, retry, signIn: handleSignIn, logout: handleLogout }}
    >
      {children}
    </AuthContext.Provider>
  )
}
