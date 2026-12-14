import React, { useEffect } from 'react';
import { ChevronRight, X } from 'lucide-react';

export type DotState = 'connected' | 'connecting' | 'offline';

export function ConnectionStatusDot({ state }: { state: DotState }) {
  return (
    <span className={`t3-dot-wrap t3-dot-${state}`} aria-hidden="true">
      <span className="t3-dot-halo" />
      <span className="t3-dot-core" />
    </span>
  );
}

export function ListSection({
  title,
  trailing,
  footer,
  children,
}: {
  title?: string;
  trailing?: React.ReactNode;
  footer?: string;
  children: React.ReactNode;
}) {
  return (
    <section className="t3-section">
      {(title || trailing) && (
        <div className="t3-section-head">
          <span className="t3-section-title">{title}</span>
          {trailing}
        </div>
      )}
      <div className="t3-section-card">{children}</div>
      {footer && <div className="t3-section-footer">{footer}</div>}
    </section>
  );
}

export function ListRow({
  icon,
  title,
  description,
  detail,
  trailing,
  chevron = false,
  onClick,
  danger = false,
}: {
  icon?: React.ReactNode;
  title: React.ReactNode;
  description?: React.ReactNode;
  detail?: React.ReactNode;
  trailing?: React.ReactNode;
  chevron?: boolean;
  onClick?: () => void;
  danger?: boolean;
}) {
  const Tag = onClick ? 'button' : 'div';
  return (
    <Tag
      type={onClick ? 'button' : undefined}
      onClick={onClick}
      className={`t3-row ${onClick ? 't3-row-clickable' : ''}`}
    >
      {icon && <span className="t3-row-icon">{icon}</span>}
      <div className="t3-row-body">
        <span className="t3-row-title" style={danger ? { color: 'var(--color-danger-foreground)' } : undefined}>
          {title}
        </span>
        {description && <span className="t3-row-desc">{description}</span>}
      </div>
      <div className="t3-row-trailing">
        {detail && <span className="t3-row-detail t3-mono">{detail}</span>}
        {trailing}
        {chevron && <ChevronRight size={15} strokeWidth={2.2} className="t3-chevron" />}
      </div>
    </Tag>
  );
}

export function ToggleSwitch({
  checked,
  disabled,
  onChange,
  label,
}: {
  checked: boolean;
  disabled?: boolean;
  onChange: (next: boolean) => void;
  label?: string;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      className={`t3-switch ${checked ? 't3-switch-on' : ''}`}
      onClick={(e) => {
        e.stopPropagation();
        if (!disabled) onChange(!checked);
      }}
    >
      <span className="t3-switch-thumb" />
    </button>
  );
}

export function Button({
  children,
  tone = 'secondary',
  size = 'default',
  fullWidth = false,
  disabled = false,
  onClick,
  type = 'button',
}: {
  children: React.ReactNode;
  tone?: 'primary' | 'contrast' | 'secondary' | 'danger' | 'text';
  size?: 'default' | 'compact';
  fullWidth?: boolean;
  disabled?: boolean;
  onClick?: () => void;
  type?: 'button' | 'submit';
}) {
  return (
    <button
      type={type}
      disabled={disabled}
      onClick={onClick}
      className={`t3-btn t3-btn-${tone} ${size === 'compact' ? 't3-btn-compact' : ''} ${fullWidth ? 't3-btn-full' : ''}`}
    >
      {children}
    </button>
  );
}

export function SegmentedControl<T extends string>({
  options,
  value,
  onChange,
}: {
  options: { id: T; label: string }[];
  value: T;
  onChange: (id: T) => void;
}) {
  return (
    <div className="t3-segmented" role="tablist">
      {options.map((opt) => (
        <button
          key={opt.id}
          type="button"
          role="tab"
          aria-selected={opt.id === value}
          className={`t3-seg-item ${opt.id === value ? 't3-seg-active' : ''}`}
          onClick={() => onChange(opt.id)}
        >
          {opt.label}
        </button>
      ))}
    </div>
  );
}

export function Sheet({
  open,
  title,
  onClose,
  rightAction,
  stickyTop,
  footer,
  children,
}: {
  open: boolean;
  title: string;
  onClose: () => void;
  rightAction?: React.ReactNode;
  stickyTop?: React.ReactNode;
  footer?: React.ReactNode;
  children: React.ReactNode;
}) {
  useEffect(() => {
    if (!open) return;
    const prev = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => {
      document.body.style.overflow = prev;
    };
  }, [open]);

  if (!open) return null;

  return (
    <div
      className="t3-sheet-backdrop"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="t3-sheet" role="dialog" aria-modal="true" aria-label={title}>
        <div className="t3-sheet-handle" />
        <div className="t3-sheet-header">
          <button type="button" className="t3-icon-circle" onClick={onClose} aria-label="Close">
            <X size={15} strokeWidth={2.2} />
          </button>
          <div className="t3-sheet-title">{title}</div>
          <div style={{ minWidth: 30, display: 'flex', justifyContent: 'flex-end' }}>
            {rightAction}
          </div>
        </div>
        {stickyTop && <div className="t3-sheet-sticky-top">{stickyTop}</div>}
        <div className="t3-sheet-body">{children}</div>
        {footer}
      </div>
    </div>
  );
}

export function Sparkline({
  values,
  positive,
  height = 28,
  width = 68,
}: {
  values: number[];
  positive?: boolean;
  height?: number;
  width?: number;
}) {
  if (!values || values.length < 2) return null;
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min || 1;
  const pts = values
    .map((v, i) => {
      const x = (i / (values.length - 1)) * width;
      const y = height - 3 - ((v - min) / span) * (height - 6);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(' ');
  const isUp = positive ?? values[values.length - 1] >= values[0];
  const stroke = isUp ? 'var(--color-connected)' : 'var(--color-danger-foreground)';
  return (
    <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} style={{ display: 'block', flexShrink: 0 }}>
      <polyline fill="none" stroke={stroke} strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" points={pts} />
    </svg>
  );
}
