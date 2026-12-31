import { useState } from 'react'
import { ArrowLeft, ArrowRight, Layers3, LockKeyhole, Mail } from 'lucide-react'
import { Link, useNavigate } from 'react-router-dom'
import { supabase } from '../auth'
import { request } from '../api'

export default function Auth({ signup = false, configurationError = false }) {
  const [isSignup, setSignup] = useState(signup)
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const navigate = useNavigate()
  async function submit(e) {
    e.preventDefault(); setMessage(''); setBusy(true)
    try {
      if (!supabase) throw new Error('Add VITE_SUPABASE_URL and VITE_SUPABASE_PUBLISHABLE_KEY to frontend/.env.local, then restart Vite.')
      if (isSignup) {
        await request('/api/auth/signup', null, { method: 'POST', body: JSON.stringify({ email, password }) })
        const result = await supabase.auth.signInWithPassword({ email, password })
        if (result.error) throw new Error('Your account was created, but sign-in did not complete. Go to Sign in and use the same email and password.')
      } else {
        const result = await supabase.auth.signInWithPassword({ email, password })
        if (result.error) throw result.error
      }
      navigate('/app')
    } catch (err) { setMessage(err.message || 'Could not authenticate. Please try again.') }
    finally { setBusy(false) }
  }
  return <div className="auth-shell"><Link className="auth-back" to="/"><ArrowLeft size={16}/> Back to arjiRAG</Link><div className="auth-card"><Link to="/" className="brand auth-brand"><span className="brand-mark"><Layers3 size={19}/></span>arji<span>RAG</span></Link><div className="eyebrow eyebrow-light">YOUR KNOWLEDGE, IN GOOD COMPANY</div><h1>{configurationError ? 'One quick setup step' : isSignup ? 'Make space for better answers.' : 'Welcome back.'}</h1><p className="auth-sub">{configurationError ? 'Connect your Supabase project to enable sign in.' : isSignup ? 'Create your private knowledge workspace.' : 'Pick up where your knowledge left off.'}</p>
    {configurationError && <div className="notice">Set <code>VITE_SUPABASE_URL</code> and <code>VITE_SUPABASE_PUBLISHABLE_KEY</code> in <code>frontend/.env.local</code>. Use your Supabase project URL and publishable key.</div>}
    {!configurationError && <form onSubmit={submit} className="auth-form"><label>Email address<div className="field-wrap"><Mail size={17}/><input type="email" autoComplete="email" required value={email} onChange={e=>setEmail(e.target.value)} placeholder="you@example.com"/></div></label><label>Password<div className="field-wrap"><LockKeyhole size={17}/><input type="password" minLength={8} autoComplete={isSignup?'new-password':'current-password'} required value={password} onChange={e=>setPassword(e.target.value)} placeholder="At least 8 characters"/></div></label><button className="button button-green auth-submit" disabled={busy}>{busy?'Please wait':isSignup?'Create account':'Sign in'} <ArrowRight size={16}/></button>{message && <div className={message.startsWith('Check')?'success-message':'error-message'}>{message}</div>}</form>}
    {!configurationError && <div className="auth-switch">{isSignup?'Already have an account?':'New to arjiRAG?'} <button onClick={()=>{setSignup(!isSignup);setMessage('')}}>{isSignup?'Sign in':'Create an account'}</button></div>}</div><div className="auth-foot"><LockKeyhole size={13}/> Private by design · Powered by your knowledge</div></div>
}
