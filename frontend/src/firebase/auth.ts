/**
 * Firebase authentication utilities
 */

import { 
  GoogleAuthProvider,
  signInWithEmailAndPassword,
  signInWithPopup,
  signOut,
  onAuthStateChanged
} from 'firebase/auth'
import { auth } from './config'

type User = Awaited<ReturnType<typeof signInWithEmailAndPassword>>['user']

// Firebase auth errors have a code property
export interface AuthError {
  code: string
  message: string
}

export type AuthUser = {
  uid: string
  email: string | null
  displayName: string | null
  photoURL: string | null
  emailVerified: boolean
}

/** Opens Google's window. Must be called straight from a click or the browser blocks it. */
export const signInWithGoogle = async (): Promise<void> => {
  const google = new GoogleAuthProvider()
  // Always ask which account: an invitation is for one of them.
  google.setCustomParameters({ prompt: 'select_account' })
  // A popup, not a redirect: redirects need third-party storage, which browsers block.
  await signInWithPopup(auth, google)
}

const reason = (error: unknown): AuthError => {
  const { code, message } = (error ?? {}) as Partial<AuthError>
  return { code: code || 'unknown', message: message || 'An error occurred' }
}

export const signIn = async (email: string, password: string): Promise<{ user: User | null; error: AuthError | null }> => {
  try {
    const userCredential = await signInWithEmailAndPassword(auth, email, password)
    return { user: userCredential.user, error: null }
  } catch (error) {
    console.error('Error signing in:', error)
    return { user: null, error: reason(error) }
  }
}

export const logout = async (): Promise<{ error: AuthError | null }> => {
  try {
    await signOut(auth)
    return { error: null }
  } catch (error) {
    console.error('Error signing out:', error)
    return { error: reason(error) }
  }
}

export const onAuthStateChange = (callback: (user: User | null) => void) => {
  return onAuthStateChanged(auth, callback)
}

export const formatAuthUser = (user: User): AuthUser => {
  return {
    uid: user.uid,
    email: user.email,
    displayName: user.displayName,
    photoURL: user.photoURL,
    emailVerified: user.emailVerified
  }
}

export const getCurrentUser = async (): Promise<User | null> => {
  try {
    return auth.currentUser
  } catch (error) {
    console.error('Error getting current user:', error)
    return null
  }
}

export const getSession = async (): Promise<string | null> => {
  try {
    const user = auth.currentUser
    if (!user) {
      console.warn('No current user found in auth')
      return null
    }
    
    const token = await user.getIdToken()
    if (!token) {
      console.warn('Failed to get ID token from user')
      return null
    }
    
    return token
  } catch (error) {
    console.error('Error getting session:', error)
    return null
  }
}

