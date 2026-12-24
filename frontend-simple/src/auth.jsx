import { useCallback, useEffect, useMemo, useState } from 'react';
import { Navigate, Outlet, useLocation } from 'react-router';
import { clearToken, getToken, login, setOnExpired, TOKEN_KEY } from './api';
import { AuthContext, useAuth } from './auth-context';

/** Signing out unmounts the dashboard, which drops its rows and closes its sockets. */
export function AuthProvider({ children }) {
  const [session, setSession] = useState(() => ({ signedIn: Boolean(getToken()), ended: null }));

  const signOut = useCallback((ended = 'signed-out') => {
    clearToken();
    setSession({ signedIn: false, ended });
  }, []);
  const signIn = useCallback(async (username, password) => {
    await login(username, password);
    setSession({ signedIn: true, ended: null });
  }, []);

  useEffect(() => {
    setOnExpired(() => signOut('expired'));
    const otherTab = (event) => {
      if ((event.key === TOKEN_KEY || event.key === null) && !getToken()) signOut('signed-out');
    };
    window.addEventListener('storage', otherTab);
    return () => window.removeEventListener('storage', otherTab);
  }, [signOut]);

  // "signed out" only explains the redirect that follows it; a later visit to the console keeps its destination
  const forget = useCallback(() => setSession((current) => (current.ended ? { ...current, ended: null } : current)), []);

  const value = useMemo(() => ({ ...session, signIn, signOut, forget }), [session, signIn, signOut, forget]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function RequireAuth() {
  const { signedIn, ended } = useAuth();
  const { pathname, search } = useLocation();
  if (signedIn) return <Outlet />;
  if (ended === 'signed-out') return <Navigate to="/login" replace />;
  const params = new URLSearchParams({ next: pathname + search, ...(ended === 'expired' && { expired: '1' }) });
  return <Navigate to={`/login?${params}`} replace />;
}
