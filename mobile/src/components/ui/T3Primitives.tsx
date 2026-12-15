import React, { useEffect, useId, useRef, useState } from 'react';
import {
  AnimatePresence,
  animate,
  motion,
  PanInfo,
  useDragControls,
  useMotionValue,
  useTransform,
} from 'motion/react';
import { ChevronRight, X } from 'lucide-react';

export type DotState = 'connected' | 'connecting' | 'offline';

const IOS_SPRING = {
  type: 'spring' as const,
  stiffness: 380,
  damping: 36,
  mass: 0.82,
};

export function ConnectionStatusDot({ state }: { state: DotState }) {
  return (
    <span className={`t3-dot-wrap t3-dot-${state}`} aria-hidden="true">
      <span className="t3-dot-halo" />
      <span className="t3-dot-core" />
    </span>
  );
}

export function Skeleton({
  width = '100%',
  height = 14,
  radius = 8,
  style,
}: {
  width?: number | string;
  height?: number | string;
  radius?: number;
  style?: React.CSSProperties;
}) {
  return (
    <span
      className="t3-skeleton"
      style={{
        width,
        height,
        borderRadius: radius,
        display: 'block',
        ...style,
      }}
      aria-hidden="true"
    />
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
        {chevron && <ChevronRight size={15} strokeWidth={2} className="t3-chevron" />}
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
      <motion.span
        className="t3-switch-thumb"
        layout
        transition={{ type: 'spring', stiffness: 520, damping: 32 }}
      />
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
    <motion.button
      type={type}
      disabled={disabled}
      onClick={onClick}
      whileTap={disabled ? undefined : { scale: 0.975 }}
      transition={{ type: 'spring', stiffness: 500, damping: 30 }}
      className={`t3-btn t3-btn-${tone} ${size === 'compact' ? 't3-btn-compact' : ''} ${fullWidth ? 't3-btn-full' : ''}`}
    >
      {children}
    </motion.button>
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
  const segId = useId();
  return (
    <div className="t3-segmented" role="tablist">
      {options.map((opt) => {
        const active = opt.id === value;
        return (
          <button
            key={opt.id}
            type="button"
            role="tab"
            aria-selected={active}
            className={`t3-seg-item ${active ? 't3-seg-active-text' : ''}`}
            onClick={() => onChange(opt.id)}
          >
            {active && (
              <motion.span
                layoutId={`seg-pill-${segId}`}
                className="t3-seg-pill"
                transition={{ type: 'spring', stiffness: 460, damping: 34 }}
              />
            )}
            <span className="t3-seg-label">{opt.label}</span>
          </button>
        );
      })}
    </div>
  );
}

/**
 * Native iOS-style Spring-Physics Draggable Bottom Sheet with Detents:
 * - Drag handle / header UP to smoothly expand to full height (95dvh)
 * - Drag handle / header DOWN to collapse back to mid height or dismiss with velocity flick
 * - Tap the grab bar to toggle between default and full height
 * - Live backdrop opacity interpolated directly from drag position (0 React re-renders per frame)
 */
export function Sheet({
  open,
  title,
  onClose,
  rightAction,
  stickyTop,
  footer,
  initialDetent = 'mid',
  children,
}: {
  open: boolean;
  title: string;
  onClose: () => void;
  rightAction?: React.ReactNode;
  stickyTop?: React.ReactNode;
  footer?: React.ReactNode;
  initialDetent?: 'mid' | 'full';
  children: React.ReactNode;
}) {
  const [detent, setDetent] = useState<'mid' | 'full'>(initialDetent);
  const dragControls = useDragControls();
  const bodyRef = useRef<HTMLDivElement | null>(null);
  const y = useMotionValue(0);
  const backdropOpacity = useTransform(y, [0, 320], [1, 0]);

  useEffect(() => {
    if (!open) return;
    setDetent(initialDetent);
    y.set(0);
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => {
      document.body.style.overflow = prevOverflow;
      window.removeEventListener('keydown', onKeyDown);
    };
  }, [open, initialDetent, onClose, y]);

  const handleDragEnd = (_event: MouseEvent | TouchEvent | PointerEvent, info: PanInfo) => {
    const offsetY = info.offset.y;
    const velocityY = info.velocity.y;

    // Fast upward flick or pulled up past 45px -> expand to full height
    if (velocityY < -360 || offsetY < -52) {
      setDetent('full');
      animate(y, 0, IOS_SPRING);
      return;
    }

    // Fast downward flick -> dismiss immediately if in mid, or step down if in full (super fast flick dismisses from full too)
    if (velocityY > 680) {
      onClose();
      return;
    }
    if (velocityY > 360 || offsetY > 115) {
      if (detent === 'full' && offsetY < 240 && velocityY < 620) {
        setDetent('mid');
        animate(y, 0, IOS_SPRING);
      } else {
        onClose();
      }
      return;
    }

    // Snap cleanly back to current detent
    animate(y, 0, IOS_SPRING);
  };

  const targetHeight = detent === 'full' ? '95dvh' : '78dvh';

  return (
    <AnimatePresence>
      {open && (
        <motion.div
          className="t3-sheet-backdrop"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          transition={{ duration: 0.18, ease: 'easeOut' }}
          style={{ opacity: backdropOpacity }}
          onClick={(e) => {
            if (e.target === e.currentTarget) onClose();
          }}
        >
          <motion.div
            className={`t3-sheet ${detent === 'full' ? 't3-sheet-full' : ''}`}
            role="dialog"
            aria-modal="true"
            aria-label={title}
            initial={{ y: '100%' }}
            animate={{ y: 0, height: targetHeight }}
            exit={{ y: '100%' }}
            transition={IOS_SPRING}
            drag="y"
            dragControls={dragControls}
            dragListener={false}
            dragConstraints={{ top: detent === 'full' ? 0 : -110, bottom: 520 }}
            dragElastic={{ top: 0.14, bottom: 0.35 }}
            onDragEnd={handleDragEnd}
            style={{ y }}
          >
            {/* Interactive Grab Bar + Header Drag Zone */}
            <div
              className="t3-sheet-drag-zone"
              onPointerDown={(e) => {
                // Don't hijack clicks on buttons inside the header
                if ((e.target as HTMLElement).closest('button, a, input')) return;
                dragControls.start(e);
              }}
            >
              <button
                type="button"
                className="t3-sheet-handle-btn"
                aria-label={detent === 'full' ? 'Collapse sheet' : 'Expand sheet to full screen'}
                onPointerDown={(e) => dragControls.start(e)}
                onClick={() => setDetent((d) => (d === 'full' ? 'mid' : 'full'))}
              >
                <span className="t3-sheet-handle" />
              </button>
              <div className="t3-sheet-header">
                <button type="button" className="t3-icon-circle" onClick={onClose} aria-label="Close">
                  <X size={15} strokeWidth={2.2} />
                </button>
                <div className="t3-sheet-title">{title}</div>
                <div style={{ minWidth: 30, display: 'flex', justifyContent: 'flex-end' }}>
                  {rightAction}
                </div>
              </div>
            </div>
            {stickyTop && <div className="t3-sheet-sticky-top">{stickyTop}</div>}
            <div ref={bodyRef} className="t3-sheet-body">
              {children}
            </div>
            {footer}
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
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
  const gradId = useId();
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
  const areaPts = `0,${height} ${pts} ${width},${height}`;
  const isUp = positive ?? values[values.length - 1] >= values[0];
  const stroke = isUp ? 'var(--color-connected)' : 'var(--color-danger-foreground)';
  return (
    <svg width="100%" height={height} viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none" style={{ display: 'block', maxWidth: width, flexShrink: 0 }}>
      <defs>
        <linearGradient id={gradId} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor={stroke} stopOpacity="0.16" />
          <stop offset="100%" stopColor={stroke} stopOpacity="0" />
        </linearGradient>
      </defs>
      <polygon points={areaPts} fill={`url(#${gradId})`} />
      <polyline fill="none" stroke={stroke} strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" points={pts} />
    </svg>
  );
}
