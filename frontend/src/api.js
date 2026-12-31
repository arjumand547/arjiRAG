const API = import.meta.env.VITE_API_URL || 'http://localhost:8000'
export async function request(path, session, options = {}) {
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
