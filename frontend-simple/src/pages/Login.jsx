import { useEffect, useState } from 'react';
import { Link, Navigate, useSearchParams } from 'react-router';
import { useAuth } from '../auth-context';
import { usePage } from '../hooks';
import { loginError, safeReturn } from '../state';
import { Notice } from '../ui';

export default function Login() {
  usePage('Sign in', 'Operator sign-in for the Aegis Sentinel console.');
  const { signedIn, signIn, forget } = useAuth();
  const [params] = useSearchParams();
  const [form, setForm] = useState({ username: '', password: '' });
  const [status, setStatus] = useState({ pending: false, error: null });

  useEffect(() => { forget(); }, [forget]);

  if (signedIn) return <Navigate to={safeReturn(params.get('next'), window.location.origin)} replace />;

  const submit = async (event) => {
    event.preventDefault();
    setStatus({ pending: true, error: null });
    try {
      await signIn(form.username, form.password);
    } catch (error) {
      setStatus({ pending: false, error: loginError(error) });
    }
  };
  const field = (name, label, props) => (
    <label className="label">{label}
      <input required name={name} value={form[name]} onChange={(e) => setForm({ ...form, [name]: e.target.value })}
        aria-describedby={status.error ? 'login-error' : undefined} className="field font-normal" {...props} />
    </label>
  );

  return (
    <div className="wrap max-w-md py-14">
      <h1>Operator sign-in</h1>
      <p className="mt-3 text-muted">The console is for whoever runs this instance. There is no sign-up.</p>
      {params.get('expired') && !status.error && (
        <div className="mt-5"><Notice title="Your session ended">Sign in again to continue where you were.</Notice></div>
      )}
      <form onSubmit={submit} className="panel mt-6 grid gap-4 p-6">
        {field('username', 'User name', { autoComplete: 'username' })}
        {field('password', 'Password', { type: 'password', autoComplete: 'current-password' })}
        {status.error && <p id="login-error" role="alert" className="text-sm font-semibold text-attack">{status.error}</p>}
        <button type="submit" className="btn btn-primary" disabled={status.pending}>
          {status.pending ? 'Signing in…' : 'Sign in'}
        </button>
      </form>
      <p className="mt-5 text-sm text-muted">No instance yet? <Link to="/guides/quickstart" className="link">Set one up</Link> or <Link to="/demo" className="link">try the demo</Link>.</p>
    </div>
  );
}
