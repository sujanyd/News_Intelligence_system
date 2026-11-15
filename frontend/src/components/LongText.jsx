import React, { useState } from 'react'

// Texts longer than this start folded, so one huge article cannot push
// everything else on the page out of reach
const PREVIEW_LENGTH = 3000

/**
 * LongText Component
 *
 * Shows a text. A very long text starts with only its first part and a
 * "Show the full text" button.
 *
 * @param {Object} props
 * @param {string} props.text
 * @param {string} [props.className]
 */
export function LongText({ text, className }) {
  const [isOpen, setIsOpen] = useState(false)

  if (text.length <= PREVIEW_LENGTH) return <p className={className}>{text}</p>

  return (
    <>
      <p className={className}>{isOpen ? text : `${text.slice(0, PREVIEW_LENGTH)}…`}</p>
      <button type="button" className="btn btn-ghost btn-sm" onClick={() => setIsOpen(!isOpen)}>
        {isOpen ? 'Show less' : `Show the full text (${text.length.toLocaleString()} characters)`}
      </button>
    </>
  )
}

export default LongText
