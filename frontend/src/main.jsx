import React, { Suspense, lazy, useEffect } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { AuthProvider, useAuth } from './auth'
import './style.css'

const Home = lazy(() => import('./pages/Home'))
const Auth = lazy(() => import('./pages/Auth'))
const Workspace = lazy(() => import('./pages/Workspace'))
const PublicChat = lazy(() => import('./pages/PublicChat'))
function Guard({ children }) {
  const { session, ready, configured } = useAuth()
  if (!ready) return <div className="screen-loader"><span className="spinner"/>Loading arjiRAG</div>
  if (!configured) return <Auth configurationError />
  return session ? children : <Navigate to="/login" replace />
}
function App() {
  useEffect(() => {
    if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js').catch(() => {})
  }, [])
  return <AuthProvider><BrowserRouter><Suspense fallback={<div className="screen-loader"><span className="spinner"/>Preparing your workspace</div>}><Routes>
    <Route path="/" element={<Home/>}/><Route path="/login" element={<Auth/>}/><Route path="/signup" element={<Auth signup/>}/>
    <Route path="/app/*" element={<Guard><Workspace/></Guard>}/><Route path="/chat/:token" element={<PublicChat/>}/><Route path="*" element={<Navigate to="/" replace/>}/>
  </Routes></Suspense></BrowserRouter></AuthProvider>
}
createRoot(document.getElementById('root')).render(<React.StrictMode><App/></React.StrictMode>)
