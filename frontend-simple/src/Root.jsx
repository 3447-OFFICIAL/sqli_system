import { lazy, Suspense, useSyncExternalStore } from 'react'

const Landing = lazy(() => import('./landing/Landing.jsx'))
const Console = lazy(() => import('./App.jsx'))

const onHash = (changed) => {
  window.addEventListener('hashchange', changed)
  return () => window.removeEventListener('hashchange', changed)
}

// the landing page is the front door; the existing console lives at /#console
export default function Root() {
  const isConsole = useSyncExternalStore(onHash, () => window.location.hash === '#console')
  return <Suspense fallback={null}>{isConsole ? <Console /> : <Landing />}</Suspense>
}
