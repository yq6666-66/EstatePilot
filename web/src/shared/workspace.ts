import { createContext, useContext } from 'react'

const defaults = { store: '松石路店', examples: true, admin: false }
export const WorkspaceContext = createContext(defaults)
export const useWorkspace = () => useContext(WorkspaceContext)
