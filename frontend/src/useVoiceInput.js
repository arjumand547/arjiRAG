import { useCallback, useEffect, useRef, useState } from 'react'

const messages = {
  'not-allowed': 'Allow microphone access in your browser to use voice input.',
  'service-not-allowed': 'Voice recognition is blocked by the browser.',
  'audio-capture': 'No microphone was found. Check your microphone connection.',
  'no-speech': 'No speech was detected. Try again and speak clearly.',
  network: 'The browser voice recognition service could not be reached.',
}

export function useVoiceInput({ language = 'en-US', onTranscript }) {
  const recognitionRef = useRef(null)
  const [supported, setSupported] = useState(false)
  const [recording, setRecording] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    setSupported(Boolean(window.SpeechRecognition || window.webkitSpeechRecognition))
    return () => recognitionRef.current?.abort()
  }, [])

  const stop = useCallback(() => recognitionRef.current?.stop(), [])
  const toggle = useCallback(() => {
    setError('')
    if (recognitionRef.current) {
      recognitionRef.current.stop()
      return
    }
    const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition
    if (!Recognition) {
      setError('Voice input is not supported by this browser. Try a recent version of Chrome or Edge.')
      return
    }
    try {
      const recognition = new Recognition()
      recognition.lang = language || 'en-US'
      recognition.interimResults = false
      recognition.maxAlternatives = 1
      recognition.onresult = event => {
        const transcript = Array.from(event.results).map(result => result[0]?.transcript || '').join(' ').trim()
        if (transcript) onTranscript(transcript)
      }
      recognition.onerror = event => setError(messages[event.error] || 'Voice input stopped. Please try again.')
      recognition.onend = () => {
        recognitionRef.current = null
        setRecording(false)
      }
      recognitionRef.current = recognition
      recognition.start()
      setRecording(true)
    } catch {
      recognitionRef.current = null
      setRecording(false)
      setError('Could not start voice input. Check microphone access and try again.')
    }
  }, [language, onTranscript])

  return { supported, recording, error, toggle, stop }
}
