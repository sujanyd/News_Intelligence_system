import { useEffect } from 'react'

// The cards that tilt, and how far (degrees) at the very edge
const TILT_SELECTOR = '.grid-metrics > .metric-card'
const MAX_TILT_DEGREES = 9

/**
 * useTilt Hook
 *
 * Makes the stat cards lean toward the mouse pointer, like a sheet of paper
 * held at one corner. It only writes CSS variables on the card under the
 * pointer; depth.css turns them into the 3D rotation and the light spot.
 *
 * It does nothing on touch screens (no hover) and for people who ask their
 * computer for reduced motion.
 *
 * @param {React.RefObject<HTMLElement>} rootRef - the element that holds the pages
 */
export function useTilt(rootRef) {
  useEffect(() => {
    const root = rootRef.current
    if (!root || typeof window.matchMedia !== 'function') return undefined
    const wantsLessMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    const canHover = window.matchMedia('(hover: hover)').matches
    if (wantsLessMotion || !canHover) return undefined

    let tiltedCard = null

    function flatten() {
      if (!tiltedCard) return
      for (const name of ['--tilt-axis-x', '--tilt-axis-y', '--tilt-angle', '--glare-x', '--glare-y']) {
        tiltedCard.style.removeProperty(name)
      }
      tiltedCard = null
    }

    function handlePointerMove(event) {
      const card = event.target instanceof Element ? event.target.closest(TILT_SELECTOR) : null
      if (card !== tiltedCard) flatten()
      if (!card) return
      tiltedCard = card

      // Where the pointer is on the card: -0.5 (left / top) to 0.5 (right / bottom)
      const box = card.getBoundingClientRect()
      const x = (event.clientX - box.left) / box.width - 0.5
      const y = (event.clientY - box.top) / box.height - 0.5

      // One rotation around one axis: the axis is at a right angle to the
      // direction of the pointer, the angle grows toward the edge
      const distance = Math.min(1, Math.hypot(x, y) * 2)
      card.style.setProperty('--tilt-axis-x', String(-y))
      card.style.setProperty('--tilt-axis-y', String(x))
      card.style.setProperty('--tilt-angle', `${(distance * MAX_TILT_DEGREES).toFixed(2)}deg`)
      card.style.setProperty('--glare-x', `${((x + 0.5) * 100).toFixed(1)}%`)
      card.style.setProperty('--glare-y', `${((y + 0.5) * 100).toFixed(1)}%`)
    }

    root.addEventListener('pointermove', handlePointerMove)
    root.addEventListener('pointerleave', flatten)
    return () => {
      root.removeEventListener('pointermove', handlePointerMove)
      root.removeEventListener('pointerleave', flatten)
      flatten()
    }
  }, [rootRef])
}
