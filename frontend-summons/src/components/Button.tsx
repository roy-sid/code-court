import type { ButtonHTMLAttributes } from 'react'

// Full class names, so Tailwind can find them. A built-up name would be purged.
const tones = { ink: 'btn-ink', blue: 'btn-blue', outline: 'btn-outline' }

export default function Button({
  tone = 'ink',
  className = '',
  type = 'button',
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { tone?: keyof typeof tones }) {
  return <button type={type} className={`btn ${tones[tone]} ${className}`} {...props} />
}
