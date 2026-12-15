import React from 'react';
import { motion } from 'motion/react';
import { BarChart3, Bot, Home, Settings, SquarePen, TrendingUp } from 'lucide-react';

export type WorkspaceTab = 'home' | 'bots' | 'markets' | 'quant' | 'settings';

const TABS: { id: WorkspaceTab; label: string; icon: React.ComponentType<{ size?: number; strokeWidth?: number }> }[] = [
  { id: 'home', label: 'Home', icon: Home },
  { id: 'bots', label: 'Bots', icon: Bot },
  { id: 'markets', label: 'Markets', icon: TrendingUp },
  { id: 'quant', label: 'Quant', icon: BarChart3 },
  { id: 'settings', label: 'Settings', icon: Settings },
];

/**
 * Floating translucent bottom navigation dock with shared-element spring pill indicator
 * + dedicated Command/Copilot action button.
 */
export function WorkspaceTabDock({
  active,
  onSelect,
  onCompose,
}: {
  active: WorkspaceTab;
  onSelect: (tab: WorkspaceTab) => void;
  onCompose: () => void;
}) {
  return (
    <div className="t3-dock-shell">
      <div className="t3-dock-inner">
        <nav className="t3-dock-capsule" aria-label="Workspace navigation">
          {TABS.map((t) => {
            const Icon = t.icon;
            const isActive = active === t.id;
            return (
              <motion.button
                key={t.id}
                type="button"
                aria-label={t.label}
                aria-current={isActive ? 'page' : undefined}
                className={`t3-dock-tab ${isActive ? 't3-dock-tab-active' : ''}`}
                whileTap={{ scale: 0.92 }}
                onClick={() => onSelect(t.id)}
              >
                {isActive && (
                  <motion.span
                    layoutId="jervis-dock-pill"
                    className="t3-dock-pill"
                    transition={{ type: 'spring', stiffness: 460, damping: 34 }}
                  />
                )}
                <span className="t3-dock-tab-content">
                  <Icon size={17} strokeWidth={isActive ? 2.15 : 1.75} />
                  <span className="t3-dock-tab-label">{t.label}</span>
                </span>
              </motion.button>
            );
          })}
        </nav>

        <motion.button
          type="button"
          className="t3-compose-fab"
          aria-label="Command and Ask Jervis"
          whileTap={{ scale: 0.91 }}
          transition={{ type: 'spring', stiffness: 480, damping: 28 }}
          onClick={onCompose}
        >
          <SquarePen size={18} strokeWidth={1.95} />
        </motion.button>
      </div>
    </div>
  );
}
