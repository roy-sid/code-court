import { createContext } from 'react'

export const Nav = createContext<{ openFiles: () => void; signOut: () => void } | null>(null)
