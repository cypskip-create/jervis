import React, { useCallback, useEffect, useId, useRef, useState } from 'react';
import { motion } from 'motion/react';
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

function getViewportHeight(): number {
  if (typeof window === 'undefined') return 780;
  return Math.round(window.visualViewport?.height || window.innerHeight || 780);
}

// Reference-counted body scroll lock: prevents overlapping/chained sheets from EVER permanently locking page scroll!
let activeSheetLocks = 0;

function lockBodyScroll(): void {
  activeSheetLocks += 1;
  if (activeSheetLocks === 1) {
    document.body.style.overflow = 'hidden';
  }
}

function unlockBodyScroll(): void {
  activeSheetLocks = Math.max(0, activeSheetLocks - 1);
  if (activeSheetLocks === 0) {
    document.body.style.overflow = '';
    document.documentElement.style.overflow = '';
  }
}

export function resetBodyScrollLockIfIdle(): void {
  if (activeSheetLocks <= 0) {
    activeSheetLocks = 0;
    document.body.style.overflow = '';
    document.documentElement.style.overflow = '';
  }
}

/**
 * Rock-solid Native iOS-style Draggable Bottom Sheet:
 * - Uses pure pixel GPU `translate3d` + Apple UIKit spring bezier (zero Framer Motion string/dvh bugs on iOS Safari!)
 * - Drag grab bar OR header UP -> smoothly expands to Full Height (94% viewport)
 * - Drag grab bar OR header DOWN -> smoothly collapses to Mid (76%) or dismisses with velocity flick + live backdrop fade
 * - Tap grab bar -> smoothly toggles Mid <-> Full
 * - Automatically adapts to iOS software keyboard (`window.visualViewport`) & blurs focused inputs on close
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
  const [rendered, setRendered] = useState(open);
  const [entered, setEntered] = useState(false);
  const [detent, setDetent] = useState<'mid' | 'full'>(initialDetent);
  const [vh, setVh] = useState<number>(() => getViewportHeight());
  const [isDragging, setIsDragging] = useState(false);
  const [dragTranslateY, setDragTranslateY] = useState(0);
  const [dragHeightPx, setDragHeightPx] = useState<number | null>(null);

  const dragRef = useRef<{
    active: boolean;
    pointerId: number;
    startY: number;
    startHeight: number;
    lastY: number;
    lastT: number;
    velocity: number;
    moved: boolean;
  }>({
    active: false,
    pointerId: -1,
    startY: 0,
    startHeight: 0,
    lastY: 0,
    lastT: 0,
    velocity: 0,
    moved: false,
  });

  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;

  const dismissCleanly = useCallback(() => {
    try {
      const el = document.activeElement as HTMLElement | null;
      if (el && typeof el.blur === 'function') el.blur();
    } catch {
      // ignore
    }
    onCloseRef.current();
  }, []);

  // Manage mount -> smooth enter -> smooth exit -> unmount lifecycle
  useEffect(() => {
    if (open) {
      setVh(getViewportHeight());
      setDetent(initialDetent);
      setDragTranslateY(0);
      setDragHeightPx(null);
      setIsDragging(false);
      setRendered(true);
      let raf2 = 0;
      const raf1 = window.requestAnimationFrame(() => {
        raf2 = window.requestAnimationFrame(() => setEntered(true));
      });
      return () => {
        window.cancelAnimationFrame(raf1);
        window.cancelAnimationFrame(raf2);
      };
    }
    setEntered(false);
    setIsDragging(false);
    setDragTranslateY(0);
    setDragHeightPx(null);
    try {
      const el = document.activeElement as HTMLElement | null;
      if (el && typeof el.blur === 'function') el.blur();
    } catch {
      // ignore
    }
    const timer = window.setTimeout(() => setRendered(false), 290);
    return () => window.clearTimeout(timer);
  }, [open, initialDetent]);

  // Reference-counted scroll lock ONLY while `open === true` (unlocks immediately when closing starts!)
  useEffect(() => {
    if (!open) return;
    lockBodyScroll();
    return () => unlockBodyScroll();
  }, [open]);

  // Track iOS visualViewport keyboard height & Escape key while rendered
  useEffect(() => {
    if (!rendered) return;
    const updateVh = () => setVh(getViewportHeight());
    window.addEventListener('resize', updateVh);
    window.visualViewport?.addEventListener('resize', updateVh);

    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') dismissCleanly();
    };
    window.addEventListener('keydown', onKeyDown);

    return () => {
      window.removeEventListener('resize', updateVh);
      window.visualViewport?.removeEventListener('resize', updateVh);
      window.removeEventListener('keydown', onKeyDown);
    };
  }, [rendered, dismissCleanly]);

  if (!rendered) return null;

  const midPx = Math.max(320, Math.round(vh * 0.76));
  const fullPx = Math.max(360, Math.round(vh * 0.94));
  const restingHeightPx = detent === 'full' ? fullPx : midPx;
  const activeHeightPx = dragHeightPx ?? restingHeightPx;

  const onDragStart = (e: React.PointerEvent<HTMLElement>) => {
    // Allow close button / header actions to click normally
    if ((e.target as HTMLElement).closest('button[data-sheet-action="1"], a, input')) return;
    e.currentTarget.setPointerCapture(e.pointerId);
    const now = performance.now();
    dragRef.current = {
      active: true,
      pointerId: e.pointerId,
      startY: e.clientY,
      startHeight: restingHeightPx,
      lastY: e.clientY,
      lastT: now,
      velocity: 0,
      moved: false,
    };
    setIsDragging(true);
  };

  const onDragMove = (e: React.PointerEvent<HTMLElement>) => {
    const st = dragRef.current;
    if (!st.active || st.pointerId !== e.pointerId) return;
    const dy = e.clientY - st.startY;
    if (Math.abs(dy) > 5) st.moved = true;

    const now = performance.now();
    const dt = Math.max(1, now - st.lastT);
    const instantVel = (e.clientY - st.lastY) / dt; // px/ms (+ down, - up)
    st.velocity = st.velocity * 0.55 + instantVel * 0.45;
    st.lastY = e.clientY;
    st.lastT = now;

    // Pulling UP -> grow height smoothly up to fullPx (+ soft rubber-band above fullPx)
    if (dy < 0) {
      const targetH = st.startHeight - dy;
      const clampedH = targetH <= fullPx ? targetH : fullPx + (targetH - fullPx) * 0.18;
      setDragHeightPx(clampedH);
      setDragTranslateY(0);
      return;
    }

    // Pulling DOWN -> if starting from full height, first shrink down to midPx, then translate downward
    const shrunk = st.startHeight - dy;
    if (shrunk >= midPx) {
      setDragHeightPx(shrunk);
      setDragTranslateY(0);
    } else {
      setDragHeightPx(midPx);
      setDragTranslateY(midPx - shrunk);
    }
  };

  const onDragEnd = (e: React.PointerEvent<HTMLElement>) => {
    const st = dragRef.current;
    if (!st.active || st.pointerId !== e.pointerId) return;
    st.active = false;
    try {
      e.currentTarget.releasePointerCapture(e.pointerId);
    } catch {
      // ignore
    }

    const dy = e.clientY - st.startY;
    const vel = st.velocity; // px/ms
    setIsDragging(false);

    // Pure tap on grab handle -> toggle mid <-> full smoothly
    if (!st.moved && (e.target as HTMLElement).closest('.t3-sheet-handle-btn')) {
      setDragHeightPx(null);
      setDragTranslateY(0);
      setDetent((d) => (d === 'full' ? 'mid' : 'full'));
      return;
    }

    // Fast upward flick OR dragged past midpoint toward full -> expand to Full
    if (vel < -0.35 || (dy < -55 && st.startHeight - dy > (midPx + fullPx) / 2)) {
      setDetent('full');
      setDragHeightPx(null);
      setDragTranslateY(0);
      return;
    }

    // Fast downward flick -> dismiss (or step down from full on moderate flick)
    if (vel > 0.72) {
      setDragHeightPx(null);
      setDragTranslateY(0);
      dismissCleanly();
      return;
    }

    if (vel > 0.35 || dragTranslateY > 105) {
      if (detent === 'full' && dragTranslateY < 130 && vel < 0.65) {
        setDetent('mid');
        setDragHeightPx(null);
        setDragTranslateY(0);
      } else {
        setDragHeightPx(null);
        setDragTranslateY(0);
        dismissCleanly();
      }
      return;
    }

    // Released mid-drag between mid and full -> snap to nearest detent
    if (dragHeightPx != null) {
      setDetent(dragHeightPx >= (midPx + fullPx) / 2 ? 'full' : 'mid');
    }
    setDragHeightPx(null);
    setDragTranslateY(0);
  };

  const backdropAlpha = !entered
    ? 0
    : isDragging && dragTranslateY > 0
      ? Math.max(0, 1 - dragTranslateY / Math.max(240, midPx * 0.7))
      : 1;

  const sheetTransform = !entered
    ? 'translate3d(0, 100%, 0)'
    : `translate3d(0, ${Math.max(0, dragTranslateY)}px, 0)`;

  return (
    <div
      className="t3-sheet-backdrop"
      style={{
        opacity: backdropAlpha,
        pointerEvents: entered ? 'auto' : 'none',
        transition: isDragging ? 'none' : 'opacity 260ms cubic-bezier(0.32, 0.72, 0, 1)',
      }}
      onClick={(e) => {
        if (e.target === e.currentTarget) dismissCleanly();
      }}
    >
      <div
        className={`t3-sheet ${detent === 'full' ? 't3-sheet-full' : ''}`}
        role="dialog"
        aria-modal="true"
        aria-label={title}
        style={{
          height: `${activeHeightPx}px`,
          maxHeight: `${fullPx}px`,
          transform: sheetTransform,
          transition: isDragging
            ? 'none'
            : 'transform 340ms cubic-bezier(0.32, 0.72, 0, 1), height 340ms cubic-bezier(0.32, 0.72, 0, 1), border-radius 260ms ease',
        }}
      >
        {/* Interactive Grab Bar + Header Drag Zone */}
        <div
          className="t3-sheet-drag-zone"
          onPointerDown={onDragStart}
          onPointerMove={onDragMove}
          onPointerUp={onDragEnd}
          onPointerCancel={onDragEnd}
        >
          <div
            className="t3-sheet-handle-btn"
            role="button"
            tabIndex={0}
            aria-label={detent === 'full' ? 'Collapse sheet' : 'Expand sheet to full screen'}
            onKeyDown={(e) => {
              if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                setDetent((d) => (d === 'full' ? 'mid' : 'full'));
              }
            }}
          >
            <span className="t3-sheet-handle" />
          </div>
          <div className="t3-sheet-header">
            <button
              type="button"
              data-sheet-action="1"
              className="t3-icon-circle"
              onClick={dismissCleanly}
              aria-label="Close"
            >
              <X size={15} strokeWidth={2.2} />
            </button>
            <div className="t3-sheet-title">{title}</div>
            <div data-sheet-action="1" style={{ minWidth: 30, display: 'flex', justifyContent: 'flex-end' }}>
              {rightAction}
            </div>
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

/**
 * Robinhood / Coinbase-style Slide-to-Confirm safety slider for live order execution & emergency flatten.
 * Prevents accidental fat-finger taps while feeling tactile and fast.
 */
export function SlideToConfirm({
  label,
  confirmLabel = 'Executing…',
  tone = 'primary',
  disabled = false,
  onConfirm,
}: {
  label: string;
  confirmLabel?: string;
  tone?: 'primary' | 'danger';
  disabled?: boolean;
  onConfirm: () => void | Promise<void>;
}) {
  const trackRef = useRef<HTMLDivElement | null>(null);
  const [progress, setProgress] = useState(0);
  const [dragging, setDragging] = useState(false);
  const [confirmed, setConfirmed] = useState(false);
  const dragState = useRef<{ active: boolean; pointerId: number; startX: number; maxPx: number }>({
    active: false,
    pointerId: -1,
    startX: 0,
    maxPx: 200,
  });

  const thumbSize = 40;

  const onDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if (disabled || confirmed) return;
    const rect = trackRef.current?.getBoundingClientRect();
    const maxPx = Math.max(80, (rect?.width || 260) - thumbSize - 8);
    e.currentTarget.setPointerCapture(e.pointerId);
    dragState.current = { active: true, pointerId: e.pointerId, startX: e.clientX, maxPx };
    setDragging(true);
  };

  const onMove = (e: React.PointerEvent<HTMLDivElement>) => {
    const st = dragState.current;
    if (!st.active || st.pointerId !== e.pointerId) return;
    const dx = Math.max(0, Math.min(st.maxPx, e.clientX - st.startX));
    setProgress(dx / st.maxPx);
  };

  const onUp = async (e: React.PointerEvent<HTMLDivElement>) => {
    const st = dragState.current;
    if (!st.active || st.pointerId !== e.pointerId) return;
    st.active = false;
    try {
      e.currentTarget.releasePointerCapture(e.pointerId);
    } catch {
      // ignore
    }
    setDragging(false);
    const dx = Math.max(0, Math.min(st.maxPx, e.clientX - st.startX));
    const ratio = dx / st.maxPx;
    if (ratio >= 0.78) {
      setProgress(1);
      setConfirmed(true);
      try {
        navigator.vibrate?.(18);
      } catch {
        // ignore
      }
      try {
        await onConfirm();
      } finally {
        window.setTimeout(() => {
          setConfirmed(false);
          setProgress(0);
        }, 450);
      }
    } else {
      setProgress(0);
    }
  };

  const maxOffset = Math.max(0, (trackRef.current?.clientWidth || 260) - thumbSize - 8);
  const translateX = Math.round(progress * maxOffset);

  return (
    <div
      ref={trackRef}
      className={`t3-slider t3-slider-${tone} ${disabled ? 't3-slider-disabled' : ''}`}
      role="slider"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={Math.round(progress * 100)}
    >
      <div
        className="t3-slider-fill"
        style={{
          width: `${Math.min(100, Math.round(progress * 100))}%`,
          transition: dragging ? 'none' : 'width 240ms cubic-bezier(0.32, 0.72, 0, 1)',
        }}
      />
      <span className="t3-slider-label" style={{ opacity: Math.max(0.18, 1 - progress * 1.15) }}>
        {confirmed ? confirmLabel : label}
      </span>
      <div
        className="t3-slider-thumb"
        onPointerDown={onDown}
        onPointerMove={onMove}
        onPointerUp={onUp}
        onPointerCancel={onUp}
        style={{
          transform: `translate3d(${translateX}px, 0, 0)`,
          transition: dragging ? 'none' : 'transform 260ms cubic-bezier(0.32, 0.72, 0, 1)',
        }}
      >
        <ChevronRight size={18} strokeWidth={2.4} />
      </div>
    </div>
  );
}
