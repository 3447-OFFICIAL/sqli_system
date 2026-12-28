import axios from 'axios';

// Set VITE_API_BASE when port 8000 is taken. A built UI is served by the API itself.
export const API_BASE = import.meta.env.VITE_API_BASE
  || (import.meta.env.DEV ? 'http://localhost:8000' : window.location.origin);
export const TOKEN_KEY = 'aegis_token';

const api = axios.create({ baseURL: API_BASE, timeout: 20000 });

export const getToken = () => localStorage.getItem(TOKEN_KEY);
export const clearToken = () => localStorage.removeItem(TOKEN_KEY);

let onExpired = () => {};
export const setOnExpired = (callback) => { onExpired = callback; };

api.interceptors.request.use((config) => {
  const token = getToken();
  if (token && config.url !== '/token') config.headers.Authorization = `Bearer ${token}`;
  return config;
});

api.interceptors.response.use(undefined, (error) => {
  // a 401 from /token is a wrong password, not an ended session
  if (error.response?.status === 401 && error.config?.url !== '/token' && getToken()) {
    clearToken();
    onExpired();
  }
  return Promise.reject(error);
});

export const login = async (username, password) => {
  const form = new FormData();
  form.append('username', username);
  form.append('password', password);
  const { data } = await api.post('/token', form);
  localStorage.setItem(TOKEN_KEY, data.access_token);
};

export const predict = async (query, endpoint) =>
  (await api.post('/predict', { query, endpoint, source_ip: 'dashboard' })).data;

export const getLogs = async ({ verdict = '', source = '', limit = 200 } = {}) => {
  const params = { limit };
  if (verdict !== '') params.verdict = verdict;
  if (source !== '') params.source = source;
  const { data } = await api.get('/logs', { params });
  if (!Array.isArray(data)) throw new Error('not the decision log');
  return data;
};

/** One decision by id, or null when the log has no such row. */
export const getDecision = async (id) => {
  try {
    return (await api.get('/decision', { params: { id } })).data;
  } catch (error) {
    if (error.response?.status === 404 || error.response?.status === 422) return null;
    throw error;
  }
};

export const review = async (id, mark) =>
  (await api.post('/logs/review', null, { params: mark ? { id, mark } : { id } })).data;

export const getHealth = async () => (await api.get('/healthz')).data;
export const getEndpoints = async () => (await api.get('/endpoints')).data;

/** The live feed's socket. The token is sent as the first message, never in the URL. */
export function connectAlerts({ onopen, onmessage, onclose }) {
  const socket = new WebSocket(`${API_BASE.replace(/^http/, 'ws')}/ws/alerts`);
  socket.onopen = () => {
    socket.send(getToken() ?? '');
    onopen?.();
  };
  socket.onclose = onclose;
  socket.onmessage = (event) => {
    try {
      onmessage(JSON.parse(event.data));
    } catch {
      // not a decision row
    }
  };
  return socket;
}
