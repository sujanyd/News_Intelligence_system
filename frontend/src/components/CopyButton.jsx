import React, { useEffect, useRef, useState } from 'react'

/**
 * CopyButton Component
 *
 * Copies a piece of text (an error ID, a stack trace…) to the clipboard and
 * says "Copied" for two seconds. If the browser blocks the clipboard it says
 * so instead of failing silently.
 *
 * @param {Object} props
 * @param {string} props.text - What to copy
 * @param {string} [props.label='Copy'] - Button text
 */
export function CopyButton({ text, label = 'Copy' }) {
  const [state, setState] = useState('idle') // 'idle' | 'copied' | 'failed'
  const timer = useRef(null)

  useEffect(() => () => clearTimeout(timer.current), [])

  async function handleCopy() {
    try {
      await navigator.clipboard.writeText(String(text ?? ''))
      setState('copied')
    } catch {
      setState('failed')
    }
    clearTimeout(timer.current)
    timer.current = setTimeout(() => setState('idle'), 2000)
  }

  const shown = state === 'copied' ? 'Copied' : state === 'failed' ? 'Copy blocked' : label
  return (
    <button type="button" className="btn btn-ghost btn-sm copy-button" onClick={handleCopy} aria-live="polite">
      {shown}
    </button>
  )
}

export default CopyButton
