import { useEffect, useState } from 'react';
import { Check, Copy } from 'lucide-react';

interface CopyButtonProps {
  text: string;
  label: string;
  className: string;
  iconOnly?: boolean;
}

export function CopyButton({ text, label, className, iconOnly }: CopyButtonProps) {
  const [status, setStatus] = useState<'idle' | 'pending' | 'copied' | 'failed'>('idle');

  useEffect(() => {
    if (status !== 'copied' && status !== 'failed') return;
    const timer = window.setTimeout(() => setStatus('idle'), status === 'copied' ? 2000 : 5000);
    return () => window.clearTimeout(timer);
  }, [status]);

  async function copy() {
    setStatus('pending');
    try {
      await navigator.clipboard.writeText(text);
      setStatus('copied');
    } catch {
      // Clipboard access may be unavailable or denied by browser policy.
      setStatus('failed');
    }
  }

  const feedback = {
    idle: label,
    pending: 'Copying…',
    copied: 'Copied!',
    failed: 'Copy failed. Try again',
  }[status];

  return (
    <button type="button" className={className} onClick={copy} title={label}
      disabled={status === 'pending'} aria-live="polite">
      {status === 'copied'
        ? <Check aria-hidden="true" className="w-3.5 h-3.5" />
        : <Copy aria-hidden="true" className="w-3.5 h-3.5" />}
      <span className={iconOnly && status !== 'failed' ? 'sr-only' : undefined}>{feedback}</span>
    </button>
  );
}
