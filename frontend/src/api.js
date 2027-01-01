const API = (import.meta.env.VITE_API_URL || (import.meta.env.DEV ? 'http://localhost:8000' : '')).replace(/\/$/, '')
export async function request(path, session, options = {}) {
  if (!API) throw new Error('The backend URL is not configured. Set VITE_API_URL in the Vercel project settings and redeploy.')
  const headers = { ...(options.headers || {}) }
  if (!(options.body instanceof FormData)) headers['Content-Type'] = 'application/json'
  if (session?.access_token) headers.Authorization = `Bearer ${session.access_token}`
  let res
  try {
    res = await fetch(`${API}${path}`, { ...options, headers })
  } catch (err) {
    if (err instanceof TypeError) throw new Error('Could not reach the arjiRAG backend. Make sure it is running and try again.')
    throw err
  }
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(data.detail || `Request failed (${res.status})`)
  return data
}
