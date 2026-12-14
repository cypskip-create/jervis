import React from 'react';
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
 * Exact replica of T3 Code's iOS 26 `T3SidebarTabBarView.swift`:
 * Floating liquid-glass tab capsule on the left + separate circular Compose button on the right.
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
              <button
                key={t.id}
                type="button"
                aria-label={t.label}
                aria-current={isActive ? 'page' : undefined}
                className={`t3-dock-tab ${isActive ? 't3-dock-tab-active' : ''}`}
                onClick={() => onSelect(t.id)}
              >
                <Icon size={20} strokeWidth={isActive ? 2.2 : 1.8} />
                <span className="t3-dock-tab-label">{t.label}</span>
              </button>
            );
          })}
        </nav>

        <button
          type="button"
          className="t3-compose-fab"
          aria-label="Command and Copilot"
          onClick={onCompose}
        >
          <SquarePen size={21} strokeWidth={2} />
        </button>
      </div>
    </div>
  );
}
