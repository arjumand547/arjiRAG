import { useEffect, useState } from 'react'
import { Download, X } from 'lucide-react'

function manualInstallSteps() {
  const agent = navigator.userAgent
  if (/iPhone|iPad|iPod/i.test(agent) || (/Macintosh/i.test(agent) && navigator.maxTouchPoints > 1)) return 'In Safari, tap Share, then choose “Add to Home Screen”.'
  if (/Macintosh/i.test(agent) && /Safari/i.test(agent) && !/Chrome/i.test(agent)) return 'In Safari, choose File, then “Add to Dock”.'
  if (/Firefox/i.test(agent)) return 'Open arjiRAG in Chrome or Edge, then use the browser menu and choose “Install arjiRAG”.'
  return 'Open your browser menu (⋮ or …) and choose “Install arjiRAG” or “Add to Home Screen”.'
}

export default function InstallAppButton() {
  const [installPrompt, setInstallPrompt] = useState(null)
  const [installed, setInstalled] = useState(false)
  const [showHelp, setShowHelp] = useState(false)

  useEffect(() => {
    const standalone = window.matchMedia('(display-mode: standalone)').matches || navigator.standalone === true
    setInstalled(standalone)
    const onBeforeInstall = event => {
      event.preventDefault()
      setInstallPrompt(event)
    }
    const onInstalled = () => {
      setInstalled(true)
      setInstallPrompt(null)
      setShowHelp(false)
    }
    window.addEventListener('beforeinstallprompt', onBeforeInstall)
    window.addEventListener('appinstalled', onInstalled)
    return () => {
      window.removeEventListener('beforeinstallprompt', onBeforeInstall)
      window.removeEventListener('appinstalled', onInstalled)
    }
  }, [])

  async function install() {
    if (!installPrompt) {
      setShowHelp(true)
      return
    }
    await installPrompt.prompt()
    const choice = await installPrompt.userChoice
    if (choice.outcome === 'accepted') setInstalled(true)
    setInstallPrompt(null)
  }

  return <>
    {!installed && <button type="button" className="button button-outline button-small install-app-button" onClick={install}>
      <Download size={15}/><span>Install app</span>
    </button>}
    {showHelp && <div className="install-help-backdrop" onClick={() => setShowHelp(false)}>
      <section className="install-help" role="dialog" aria-modal="true" aria-labelledby="install-help-title" onClick={event => event.stopPropagation()}>
        <button type="button" className="install-help-close" aria-label="Close" onClick={() => setShowHelp(false)}><X size={17}/></button>
        <div className="install-help-icon"><Download size={19}/></div>
        <h2 id="install-help-title">Install arjiRAG</h2>
        <p>{manualInstallSteps()}</p>
        <button type="button" className="button button-green" onClick={() => setShowHelp(false)}>Got it</button>
      </section>
    </div>}
  </>
}
