import { useEffect, type ReactNode } from 'react';
import { createPortal } from 'react-dom';

type Children = { children?: ReactNode; className?: string };

export function Card({ children, className = '' }: Children) {
  return (
    <section className={`rounded-xl border border-slate-700/60 bg-slate-900/70 shadow-sm ${className}`}>
      {children}
    </section>
  );
}

export function CardHeader({ title, subtitle, actions }: { title: ReactNode; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <header className="flex items-start justify-between gap-3 border-b border-slate-700/50 px-4 py-3">
      <div className="min-w-0">
        <h3 className="truncate text-sm font-semibold text-slate-100">{title}</h3>
        {subtitle && <p className="mt-0.5 truncate text-xs text-slate-400">{subtitle}</p>}
      </div>
      {actions && <div className="flex shrink-0 items-center gap-2">{actions}</div>}
    </header>
  );
}

type Variant = 'primary' | 'ghost' | 'danger' | 'subtle';
const VARIANTS: Record<Variant, string> = {
  primary: 'bg-amber-500 text-slate-950 hover:bg-amber-400 font-semibold',
  ghost: 'border border-slate-600 text-slate-200 hover:border-slate-400 hover:bg-slate-800',
  subtle: 'text-slate-300 hover:bg-slate-800 hover:text-slate-100',
  danger: 'border border-red-500/50 text-red-300 hover:bg-red-500/10',
};

export function Button({
  children, onClick, variant = 'ghost', disabled, type = 'button', title, className = '',
}: Children & { onClick?: () => void; variant?: Variant; disabled?: boolean; type?: 'button' | 'submit'; title?: string }) {
  return (
    <button
      type={type}
      title={title}
      disabled={disabled}
      onClick={onClick}
      className={`inline-flex shrink-0 items-center justify-center gap-1.5 whitespace-nowrap rounded-lg px-3 py-1.5 text-xs transition-colors focus-visible:outline-2 focus-visible:outline-amber-400 disabled:cursor-not-allowed disabled:opacity-40 ${VARIANTS[variant]} ${className}`}
    >
      {children}
    </button>
  );
}

export function Field({ label, hint, children }: { label: string; hint?: ReactNode; children: ReactNode }) {
  return (
    <label className="flex flex-col gap-1 text-xs">
      <span className="font-medium text-slate-300">{label}</span>
      {children}
      {hint && <span className="text-[11px] leading-snug text-slate-500">{hint}</span>}
    </label>
  );
}

const inputCls =
  'w-full rounded-lg border border-slate-600 bg-slate-950/60 px-2.5 py-1.5 text-sm text-slate-100 tabular-nums placeholder:text-slate-600 focus:border-amber-400 focus:outline-none';

export function NumberInput({
  value, onChange, step = 1, min, max, disabled,
}: { value: number | null; onChange: (v: number) => void; step?: number; min?: number; max?: number; disabled?: boolean }) {
  return (
    <input
      type="number"
      className={inputCls}
      value={value ?? ''}
      step={step}
      min={min}
      max={max}
      disabled={disabled}
      onChange={(e) => onChange(e.target.value === '' ? Number.NaN : Number(e.target.value))}
    />
  );
}

export function TextInput({ value, onChange, placeholder }: { value: string; onChange: (v: string) => void; placeholder?: string }) {
  return <input className={inputCls} value={value} placeholder={placeholder} onChange={(e) => onChange(e.target.value)} />;
}

export function Select<T extends string>({
  value, onChange, options, disabled,
}: { value: T; onChange: (v: T) => void; options: { value: T; label: string }[]; disabled?: boolean }) {
  return (
    <select className={inputCls} value={value} disabled={disabled} onChange={(e) => onChange(e.target.value as T)}>
      {options.map((o) => (
        <option key={o.value} value={o.value}>
          {o.label}
        </option>
      ))}
    </select>
  );
}

export function Toggle({ checked, onChange, label, disabled }: { checked: boolean; onChange: (v: boolean) => void; label: string; disabled?: boolean }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={`relative h-6 w-11 shrink-0 rounded-full border transition-colors disabled:opacity-40 ${
        checked ? 'border-amber-400 bg-amber-500/80' : 'border-slate-600 bg-slate-800'
      }`}
    >
      <span
        className={`absolute left-0 top-0.5 h-4.5 w-4.5 rounded-full bg-white shadow transition-transform ${
          checked ? 'translate-x-5.5' : 'translate-x-0.5'
        }`}
      />
    </button>
  );
}

type Tone = 'neutral' | 'active' | 'alarm' | 'warning' | 'muted';
const TONES: Record<Tone, string> = {
  neutral: 'border-slate-600 bg-slate-800 text-slate-200',
  active: 'border-amber-500/40 bg-amber-500/10 text-amber-200',
  alarm: 'border-red-500/60 bg-red-500/15 text-red-200',
  warning: 'border-yellow-400/60 bg-yellow-400/10 text-yellow-200',
  muted: 'border-slate-700 bg-slate-900 text-slate-400',
};

export function Badge({ children, tone = 'neutral', title }: Children & { tone?: Tone; title?: string }) {
  return (
    <span title={title} className={`inline-flex max-w-full items-center gap-1 whitespace-nowrap rounded-md border px-1.5 py-0.5 text-[11px] font-medium ${TONES[tone]}`}>
      {children}
    </span>
  );
}

export function Stat({ label, value, unit, emphasis }: { label: string; value: ReactNode; unit?: string; emphasis?: boolean }) {
  return (
    <div className="min-w-0">
      <div className="text-[11px] uppercase tracking-wide text-slate-500">{label}</div>
      <div className={`tabular-nums ${emphasis ? 'text-xl font-semibold text-slate-50' : 'text-sm text-slate-200'}`}>
        {value}
        {unit && <span className="ml-1 text-xs font-normal text-slate-400">{unit}</span>}
      </div>
    </div>
  );
}

export function Modal({ title, onClose, children, wide }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);
  // Portal to <body>: an ancestor with backdrop-filter/transform (e.g. the sticky top bar)
  // would otherwise become the containing block of this fixed overlay and trap it.
  return createPortal(
    <div className="fixed inset-0 z-[100] flex items-start justify-center overflow-y-auto bg-slate-950/80 p-4 backdrop-blur-sm" onMouseDown={onClose}>
      <div
        role="dialog"
        aria-modal="true"
        aria-label={title}
        onMouseDown={(e) => e.stopPropagation()}
        className={`my-8 w-full ${wide ? 'max-w-6xl' : 'max-w-2xl'} rounded-2xl border border-slate-700 bg-slate-900 shadow-2xl`}
      >
        <header className="flex items-center justify-between border-b border-slate-700/60 px-5 py-3">
          <h2 className="text-base font-semibold text-slate-100">{title}</h2>
          <Button variant="subtle" onClick={onClose} title="Cerrar (Esc)">
            ✕
          </Button>
        </header>
        <div className="p-5">{children}</div>
      </div>
    </div>,
    document.body,
  );
}

export function ErrorNote({ message }: { message: string | null }) {
  if (!message) return null;
  return (
    <p role="alert" className="rounded-lg border border-red-500/50 bg-red-500/10 px-3 py-2 text-xs text-red-200">
      {message}
    </p>
  );
}

export function SectionTitle({ children }: Children) {
  return <h4 className="mb-2 text-[11px] font-semibold uppercase tracking-wider text-slate-500">{children}</h4>;
}
