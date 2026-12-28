"use client";

import React, { useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  BarChart3,
  Bell,
  CalendarDays,
  ChevronLeft,
  ChevronRight,
  Clock,
  ClipboardList,
  LayoutGrid,
  LogOut,
  Map,
  MoreHorizontal,
  Plug,
  Users,
  X,
} from "lucide-react";
import { canAccessNav, type StaffRole } from "@/lib/workspaceTypes";

interface NavItem {
  key: string;
  label: string;
  shortLabel: string;
  href: string;
  group: "OPERATIONS" | "MANAGEMENT" | "SYSTEM";
  Icon: React.ComponentType<{ className?: string }>;
}

export function Sidebar({
  outletId,
  role,
  collapsed,
  onToggleCollapse,
  alertCount,
  onOpenAlerts,
  onSignOut,
}: {
  outletId: string;
  role: StaffRole;
  collapsed: boolean;
  onToggleCollapse: () => void;
  alertCount: number;
  onOpenAlerts: () => void;
  onSignOut: () => void;
}) {
  const pathname = usePathname();
  const [moreOpen, setMoreOpen] = useState(false);

  const allItems: NavItem[] = [
    {
      key: "floor",
      label: "Live Floor",
      shortLabel: "Floor",
      href: `/staff/${outletId}/floor`,
      group: "OPERATIONS",
      Icon: LayoutGrid,
    },
    {
      key: "reservations",
      label: "Reservations",
      shortLabel: "Bookings",
      href: `/staff/${outletId}/reservations`,
      group: "OPERATIONS",
      Icon: CalendarDays,
    },
    {
      key: "waitlist",
      label: "Waitlist",
      shortLabel: "Waitlist",
      href: `/staff/${outletId}/waitlist`,
      group: "OPERATIONS",
      Icon: Clock,
    },
    {
      key: "server",
      label: role === "server" ? "My Section" : "Service",
      shortLabel: "Service",
      href: `/staff/${outletId}/server`,
      group: "OPERATIONS",
      Icon: ClipboardList,
    },
    {
      key: "editor",
      label: "Floor Layout",
      shortLabel: "Layout",
      href: `/staff/${outletId}/editor`,
      group: "MANAGEMENT",
      Icon: Map,
    },
    {
      key: "staff",
      label: "Staff",
      shortLabel: "Staff",
      href: `/staff/${outletId}/staff`,
      group: "MANAGEMENT",
      Icon: Users,
    },
    {
      key: "owner",
      label: "Analytics",
      shortLabel: "Analytics",
      href: `/staff/${outletId}/owner`,
      group: "MANAGEMENT",
      Icon: BarChart3,
    },
    {
      key: "integrations",
      label: "Integrations",
      shortLabel: "Links",
      href: `/staff/${outletId}/integrations`,
      group: "MANAGEMENT",
      Icon: Plug,
    },
  ];

  const visibleItems = allItems.filter((item) => canAccessNav(role, item.key));
  const opsItems = visibleItems.filter((i) => i.group === "OPERATIONS");
  const mgmtItems = visibleItems.filter((i) => i.group === "MANAGEMENT");

  const hasMobileOverflow = visibleItems.length > 4;
  const mobileItems = hasMobileOverflow ? visibleItems.slice(0, 3) : visibleItems;
  const overflowItems = hasMobileOverflow ? visibleItems.slice(3) : [];
  const overflowActive = overflowItems.some(
    (item) => pathname === item.href || pathname.startsWith(`${item.href}/`)
  );

  const renderGroup = (title: string, items: NavItem[]) => {
    if (items.length === 0) return null;
    return (
      <div className="space-y-1">
        {!collapsed && (
          <p className="px-3 pb-1 text-[10px] font-semibold uppercase tracking-wider text-slate-400">
            {title}
          </p>
        )}
        {items.map((item) => {
          const active = pathname === item.href || pathname.startsWith(`${item.href}/`);
          const Icon = item.Icon;
          return (
            <Link
              key={item.key}
              href={item.href}
              title={collapsed ? item.label : undefined}
              aria-current={active ? "page" : undefined}
              className={`flex min-h-[40px] items-center gap-2.5 rounded-lg px-3 py-2 text-sm font-medium transition-colors duration-150 ${
                active
                  ? "bg-brand-700 text-white"
                  : "text-slate-300 hover:bg-tp-sidebarHover hover:text-white"
              } ${collapsed ? "justify-center px-2" : ""}`}
            >
              <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
              {!collapsed && <span className="truncate">{item.label}</span>}
            </Link>
          );
        })}
      </div>
    );
  };

  return (
    <>
      {/* Desktop & tablet sidebar */}
      <aside
        className={`hidden shrink-0 flex-col bg-tp-sidebar text-white transition-[width] duration-150 md:flex ${
          collapsed ? "w-16" : "w-56"
        }`}
      >
        <div
          className={`flex h-14 items-center border-b border-slate-800 px-3 ${
            collapsed ? "justify-center" : "justify-between"
          }`}
        >
          {!collapsed && (
            <Link href={visibleItems[0]?.href || `/staff/${outletId}/floor`} className="flex items-center gap-2">
              <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-brand-700 text-xs font-bold text-white">
                TP
              </span>
              <span className="text-sm font-semibold tracking-tight text-white">TablePilot</span>
            </Link>
          )}
          <button
            type="button"
            onClick={onToggleCollapse}
            aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            className="flex h-8 w-8 items-center justify-center rounded-lg text-slate-400 hover:bg-tp-sidebarHover hover:text-white"
          >
            {collapsed ? <ChevronRight className="h-4 w-4" /> : <ChevronLeft className="h-4 w-4" />}
          </button>
        </div>

        <nav aria-label="Restaurant navigation" className="flex-1 space-y-5 overflow-y-auto px-2 py-4">
          {renderGroup("Operations", opsItems)}
          {renderGroup("Management", mgmtItems)}
          <div className="space-y-1">
            {!collapsed && (
              <p className="px-3 pb-1 text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                System
              </p>
            )}
            <button
              type="button"
              onClick={onOpenAlerts}
              title={collapsed ? "Notifications" : undefined}
              className={`flex min-h-[40px] w-full items-center gap-2.5 rounded-lg px-3 py-2 text-sm font-medium text-slate-300 transition-colors duration-150 hover:bg-tp-sidebarHover hover:text-white ${
                collapsed ? "justify-center px-2" : ""
              }`}
            >
              <Bell className="h-4 w-4 shrink-0" aria-hidden="true" />
              {!collapsed && (
                <>
                  <span className="flex-1 truncate text-left">Notifications</span>
                  {alertCount > 0 && (
                    <span className="rounded-full bg-red-600 px-1.5 py-0.5 text-[10px] font-bold text-white tabular-nums">
                      {alertCount}
                    </span>
                  )}
                </>
              )}
            </button>
          </div>
        </nav>

        <div className="border-t border-slate-800 p-2">
          <button
            type="button"
            onClick={onSignOut}
            title={collapsed ? "Sign out" : undefined}
            data-testid="sidebar-sign-out"
            className={`flex min-h-[40px] w-full items-center gap-2.5 rounded-lg px-3 py-2 text-sm font-medium text-slate-300 transition-colors hover:bg-tp-sidebarHover hover:text-white ${
              collapsed ? "justify-center px-2" : ""
            }`}
          >
            <LogOut className="h-4 w-4 shrink-0" aria-hidden="true" />
            {!collapsed && <span>Sign out</span>}
          </button>
        </div>
      </aside>

      {/* Mobile overflow drawer */}
      {hasMobileOverflow && moreOpen && (
        <div
          className="fixed inset-0 z-50 flex flex-col justify-end bg-slate-900/40 md:hidden"
          onClick={() => setMoreOpen(false)}
          role="dialog"
          aria-modal="true"
          aria-label="More navigation"
        >
          <div
            className="rounded-t-2xl border-t border-tp-border bg-white p-4 pb-6 shadow-panel"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="mb-3 flex items-center justify-between">
              <p className="text-sm font-semibold text-tp-ink">More pages</p>
              <button
                type="button"
                aria-label="Close more navigation"
                onClick={() => setMoreOpen(false)}
                className="flex h-9 w-9 items-center justify-center rounded-lg text-tp-muted hover:bg-slate-100"
              >
                <X className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>
            <div className="grid grid-cols-2 gap-2">
              {overflowItems.map((item) => {
                const active = pathname === item.href || pathname.startsWith(`${item.href}/`);
                const Icon = item.Icon;
                return (
                  <Link
                    key={item.key}
                    href={item.href}
                    aria-current={active ? "page" : undefined}
                    onClick={() => setMoreOpen(false)}
                    className={`flex min-h-[44px] items-center gap-2.5 rounded-lg border px-3 py-2 text-sm font-medium ${
                      active
                        ? "border-brand-700 bg-brand-50 text-brand-700"
                        : "border-tp-border text-tp-ink hover:bg-slate-50"
                    }`}
                  >
                    <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                    <span className="truncate">{item.label}</span>
                  </Link>
                );
              })}
            </div>
            <div className="mt-3 border-t border-tp-border pt-3">
              <button
                type="button"
                onClick={() => {
                  setMoreOpen(false);
                  onSignOut();
                }}
                className="flex min-h-[44px] w-full items-center justify-center gap-2 rounded-lg border border-tp-border text-sm font-medium text-tp-muted hover:bg-slate-50"
              >
                <LogOut className="h-4 w-4" aria-hidden="true" />
                <span>Sign out</span>
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Mobile bottom navigation */}
      <nav
        aria-label="Mobile navigation"
        className="fixed inset-x-0 bottom-0 z-40 flex h-16 items-center justify-around border-t border-tp-border bg-white px-1 shadow-panel md:hidden"
      >
        {mobileItems.map((item) => {
          const active = pathname === item.href || pathname.startsWith(`${item.href}/`);
          const Icon = item.Icon;
          return (
            <Link
              key={item.key}
              href={item.href}
              aria-current={active ? "page" : undefined}
              className={`flex min-h-[44px] min-w-[56px] flex-col items-center justify-center gap-0.5 rounded-lg px-2 py-1 text-[11px] font-medium ${
                active ? "text-brand-700" : "text-tp-muted"
              }`}
            >
              <Icon className="h-4 w-4" aria-hidden="true" />
              <span>{item.shortLabel}</span>
            </Link>
          );
        })}
        {hasMobileOverflow ? (
          <button
            type="button"
            aria-label="More navigation"
            aria-expanded={moreOpen}
            onClick={() => setMoreOpen((v) => !v)}
            className={`flex min-h-[44px] min-w-[56px] flex-col items-center justify-center gap-0.5 rounded-lg px-2 py-1 text-[11px] font-medium ${
              overflowActive || moreOpen ? "text-brand-700" : "text-tp-muted"
            }`}
          >
            <MoreHorizontal className="h-4 w-4" aria-hidden="true" />
            <span>More</span>
          </button>
        ) : (
          <button
            type="button"
            onClick={onSignOut}
            className="flex min-h-[44px] min-w-[56px] flex-col items-center justify-center gap-0.5 rounded-lg px-2 py-1 text-[11px] font-medium text-tp-muted"
          >
            <LogOut className="h-4 w-4" aria-hidden="true" />
            <span>Sign out</span>
          </button>
        )}
      </nav>
    </>
  );
}
