"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { CheckSquare, LayoutGrid, Map as MapIcon, Moon, RefreshCw, Sun, User, WifiOff } from "lucide-react";
import { API_BASE, ApiError, apiFetch, newIdempotencyKey } from "@/lib/api";
import { getTranslations, type Locale } from "@/lib/i18n";
import type { FloorSnapshot, ServiceTask, StaffIdentity } from "@/lib/workspaceTypes";
import { ServerTableCard } from "@/components/server/ServerTableCard";
import { ServerTasksPanel } from "@/components/server/ServerTasksPanel";
import { ServerFloorMiniView } from "@/components/server/ServerFloorMiniView";
import { ServerProfilePanel } from "@/components/server/ServerProfilePanel";
import { ErrorState } from "@/components/ui/ErrorState";
import { LoadingState } from "@/components/ui/LoadingState";
import { ToastProvider } from "@/components/ui/ToastProvider";

type ServerTab = "tables" | "tasks" | "floor" | "profile";

function ServerWorkspaceInner() {
  const params = useParams<{ outletId: string }>();
  const router = useRouter();
  const outletId = params.outletId;

  const [identity, setIdentity] = useState<StaffIdentity | null>(null);
  const [data, setData] = useState<FloorSnapshot | null>(null);
  const [tasks, setTasks] = useState<ServiceTask[]>([]);
  const [tab, setTab] = useState<ServerTab>("tables");
  const [tableFilter, setTableFilter] = useState<"active" | "all">("active");
  const [locale, setLocale] = useState<Locale>("en");
  const [darkMode, setDarkMode] = useState(false);

  const [offline, setOffline] = useState(false);
  const [lastSyncedAt, setLastSyncedAt] = useState<string | null>(null);
  const [authRequired, setAuthRequired] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const latestRevRef = useRef<number>(-1);

  const t = useMemo(() => getTranslations(locale), [locale]);

  const loadAll = useCallback(
    async (force = false) => {
      try {
        const [meRes, flRes, tkRes] = await Promise.all([
          apiFetch<StaffIdentity>("/auth/me"),
          apiFetch<FloorSnapshot>(`/outlets/${outletId}/floor`),
          apiFetch<{ tasks: ServiceTask[] }>(`/outlets/${outletId}/tasks`),
        ]);
        // Respect revision ordering so out-of-order stale responses never overwrite newer state
        if (force || flRes.data.revision >= latestRevRef.current) {
          latestRevRef.current = flRes.data.revision;
          setData(flRes.data);
          setIdentity(meRes.data);
          setTasks(tkRes.data.tasks || []);
        }
        setAuthRequired(false);
        setOffline(false);
        setErrorMsg(null);
        setLastSyncedAt(flRes.data.as_of_utc || null);
      } catch (err) {
        setOffline(true);
        if (err instanceof ApiError && err.status === 401) {
          setAuthRequired(true);
          setData(null);
          setTasks([]);
          setIdentity(null);
          return;
        }
        if (err instanceof ApiError && err.status === 403) {
          setErrorMsg(err.message);
          return;
        }
        setErrorMsg(err instanceof ApiError ? err.message : "Connection unavailable.");
      }
    },
    [outletId]
  );

  useEffect(() => {
    void loadAll(true);
  }, [loadAll]);

  // Live SSE updates with revision hint + 10s polling fallback
  useEffect(() => {
    if (authRequired) return;
    let es: EventSource | null = null;
    try {
      es = new EventSource(`${API_BASE}/outlets/${outletId}/events`, {
        withCredentials: true,
      });
      es.onopen = () => {
        void loadAll(false);
      };
      es.onmessage = () => {
        void loadAll(false);
      };
      es.onerror = () => {
        // Fallback polling continues; never treat open SSE alone as fresh data
      };
    } catch {
      // Polling fallback below
    }
    const poll = window.setInterval(() => void loadAll(false), 10000);
    return () => {
      if (es) es.close();
      window.clearInterval(poll);
    };
  }, [outletId, loadAll, authRequired]);

  const handleAction = async (
    action: string,
    payload: Record<string, unknown>,
    ifMatch?: number
  ) => {
    if (offline) return;
    setBusy(true);
    setErrorMsg(null);
    try {
      await apiFetch(`/outlets/${outletId}/actions`, {
        method: "POST",
        idempotencyKey: newIdempotencyKey(action),
        ifMatch,
        body: JSON.stringify({ action, payload }),
      });
      await loadAll(true);
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "Action could not be confirmed.");
    } finally {
      setBusy(false);
    }
  };

  const handleTaskAction = async (
    taskId: string,
    action: string,
    version: number,
    reason?: string
  ) => {
    if (offline) return;
    setBusy(true);
    setErrorMsg(null);
    try {
      await apiFetch(`/outlets/${outletId}/tasks/${taskId}/actions`, {
        method: "POST",
        idempotencyKey: newIdempotencyKey(`tk-${action}`),
        ifMatch: version,
        body: JSON.stringify({ action, payload: reason ? { reason } : {} }),
      });
      await loadAll(true);
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "Task update failed.");
    } finally {
      setBusy(false);
    }
  };

  const handleCreateTask = async (payload: {
    section_code: string;
    task_type: string;
    title: string;
    table_id?: string;
    priority: string;
    notes?: string;
  }) => {
    if (offline) return;
    setBusy(true);
    setErrorMsg(null);
    try {
      await apiFetch(`/outlets/${outletId}/tasks`, {
        method: "POST",
        idempotencyKey: newIdempotencyKey("tk-new"),
        body: JSON.stringify(payload),
      });
      await loadAll(true);
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "Could not create task.");
    } finally {
      setBusy(false);
    }
  };

  const handleSignOut = async () => {
    try {
      await apiFetch("/auth/logout", { method: "POST" });
    } catch {
      // Clear local state regardless
    }
    setData(null);
    setTasks([]);
    setIdentity(null);
    router.push("/staff/login");
  };

  const tables = data?.tables || [];
  const activeOrCleaning = tables.filter((tb) => tb.session !== null || tb.physical_state === "CLEANING");
  const shownTables = tableFilter === "active" && activeOrCleaning.length > 0 ? activeOrCleaning : tables;
  const totalCovers = tables.reduce((s, tb) => s + (tb.session && tb.physical_state === "OCCUPIED" ? tb.session.party_size : 0), 0);
  const urgentNotesCount = tables.filter((tb) => Boolean(tb.session?.service_notes && !tb.session.notes_acknowledged)).length;

  const rootCls = darkMode ? "bg-slate-950 text-slate-100" : "bg-tp-bg text-tp-ink";
  const headerCls = darkMode ? "border-slate-800 bg-[#141b24]" : "border-tp-border bg-[#0f141b]";
  const navCls = darkMode ? "border-slate-800 bg-[#141b24]" : "border-tp-border bg-[#0f141b]";

  if (authRequired) {
    return (
      <main className={`flex min-h-screen items-center justify-center p-6 ${rootCls}`}>
        <div className="w-full max-w-sm rounded-2xl border border-tp-border bg-[#0f141b] p-6 text-center text-tp-ink shadow-panel">
          <h1 className="text-lg font-bold">Staff sign-in required</h1>
          <p className="mt-1 text-xs text-tp-muted">Your session expired or was revoked.</p>
          <button
            type="button"
            onClick={() => router.push("/staff/login")}
            className="mt-4 inline-flex min-h-[48px] w-full items-center justify-center rounded-xl bg-[#a3ff52] px-4 text-sm font-bold text-[#090c10] font-semibold"
          >
            Sign in again
          </button>
        </div>
      </main>
    );
  }

  return (
    <div className={`flex min-h-screen flex-col ${rootCls}`}>
      {/* Compact Sticky Mobile Header */}
      <header className={`sticky top-0 z-30 border-b px-3.5 py-2.5 ${headerCls}`}>
        <div className="mx-auto flex max-w-4xl items-center justify-between gap-2">
          <div className="min-w-0">
            <h1 className="truncate text-sm font-extrabold">
              {identity?.display_name || "Section Service"} ·{" "}
              <span data-testid="server-live-section" className="text-brand-600">
                {data?.section_scope || identity?.section_scope || "All Sections"}
              </span>
            </h1>
            <p className={`truncate text-[11px] ${darkMode ? "text-slate-400" : "text-tp-muted"}`}>
              {data?.outlet.name || "TablePilot"} · {data?.current_shift?.name || "Dinner"} ·{" "}
              {t.lastSync}:{" "}
              {lastSyncedAt
                ? new Date(lastSyncedAt).toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata" })
                : "—"}
            </p>
          </div>
          <div className="flex shrink-0 items-center gap-1.5">
            <button
              type="button"
              aria-label="Toggle low-light dark theme"
              onClick={() => setDarkMode((d) => !d)}
              className={`inline-flex h-10 w-10 items-center justify-center rounded-xl border ${
                darkMode ? "border-slate-700 bg-slate-800 text-amber-300" : "border-tp-border bg-tp-bg text-tp-ink"
              }`}
            >
              {darkMode ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
            </button>
            <button
              type="button"
              aria-label="Refresh floor"
              onClick={() => void loadAll(true)}
              className={`inline-flex h-10 w-10 items-center justify-center rounded-xl border ${
                darkMode ? "border-slate-700 bg-slate-800 text-slate-100" : "border-tp-border bg-tp-bg text-tp-ink"
              }`}
            >
              <RefreshCw className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* Summary Strip */}
        <div className="mx-auto mt-2 grid max-w-4xl grid-cols-4 gap-1.5 text-center text-[11px]">
          <div className={`rounded-lg py-1 ${darkMode ? "bg-slate-800" : "bg-tp-subtle"}`}>
            <div className="font-extrabold tabular-nums">{activeOrCleaning.length}</div>
            <div className="opacity-75">{t.activeTables}</div>
          </div>
          <div className={`rounded-lg py-1 ${darkMode ? "bg-slate-800" : "bg-tp-subtle"}`}>
            <div className="font-extrabold tabular-nums">{totalCovers}</div>
            <div className="opacity-75">{t.covers}</div>
          </div>
          <div className={`rounded-lg py-1 ${darkMode ? "bg-slate-800" : "bg-tp-subtle"}`}>
            <div className="font-extrabold tabular-nums">{tasks.length}</div>
            <div className="opacity-75">{t.openTasks}</div>
          </div>
          <div
            className={`rounded-lg py-1 ${
              urgentNotesCount > 0
                ? "bg-amber-600 text-white"
                : darkMode
                  ? "bg-slate-800"
                  : "bg-tp-subtle"
            }`}
          >
            <div className="font-extrabold tabular-nums">{urgentNotesCount}</div>
            <div className="opacity-90">{t.urgentNotes}</div>
          </div>
        </div>
      </header>

      {/* Main Content */}
      <main className="mx-auto w-full max-w-4xl flex-1 space-y-3 px-3.5 py-3 pb-28 scroll-pb-28">
        {offline && (
          <div
            role="alert"
            data-testid="server-offline-banner"
            className="flex items-center justify-between gap-2 rounded-xl border border-amber-400/45 bg-amber-500/12 p-3 text-xs font-semibold text-amber-100"
          >
            <span className="flex items-center gap-2">
              <WifiOff className="h-4 w-4 shrink-0" aria-hidden="true" />
              {t.offlineBanner}
            </span>
            <button
              type="button"
              onClick={() => void loadAll(true)}
              className="rounded-lg bg-amber-600 px-3 py-1.5 font-bold text-white"
            >
              {t.reconnect}
            </button>
          </div>
        )}

        {errorMsg && !offline && <ErrorState title="Update rejected" description={errorMsg} />}

        {!data && !errorMsg ? (
          <LoadingState label="Loading section workspace…" rows={4} />
        ) : (
          <>
            {tab === "tables" && (
              <div className="space-y-3">
                <div className="flex items-center justify-between">
                  <div className="inline-flex rounded-xl border border-tp-border bg-[#0f141b] p-0.5 text-xs font-semibold text-tp-ink">
                    <button
                      type="button"
                      onClick={() => setTableFilter("active")}
                      className={`min-h-[36px] rounded-lg px-3 ${
                        tableFilter === "active" ? "bg-[#a3ff52] text-[#090c10] font-semibold" : "text-tp-muted"
                      }`}
                    >
                      Active ({activeOrCleaning.length})
                    </button>
                    <button
                      type="button"
                      onClick={() => setTableFilter("all")}
                      className={`min-h-[36px] rounded-lg px-3 ${
                        tableFilter === "all" ? "bg-[#a3ff52] text-[#090c10] font-semibold" : "text-tp-muted"
                      }`}
                    >
                      All ({tables.length})
                    </button>
                  </div>
                </div>
                <div className="grid gap-3 md:grid-cols-2">
                  {shownTables.map((tb) => (
                    <ServerTableCard
                      key={tb.id}
                      table={tb}
                      tasks={tasks}
                      nowUtcIso={data?.as_of_utc || null}
                      role={data?.actor_role || "server"}
                      t={t}
                      darkMode={darkMode}
                      busy={busy}
                      offline={offline}
                      onAction={handleAction}
                      onQuickTask={async (tbl, ttype) => {
                        await handleCreateTask({
                          section_code: tbl.section_code,
                          task_type: ttype,
                          title: `${t.taskTypes[ttype] || ttype} · ${tbl.label}`,
                          table_id: tbl.id,
                          priority: ttype === "MANAGER_ASSISTANCE" || ttype === "ACCESSIBILITY_ASSISTANCE" ? "URGENT" : "HIGH",
                        });
                      }}
                    />
                  ))}
                </div>
              </div>
            )}

            {tab === "tasks" && (
              <ServerTasksPanel
                tasks={tasks}
                tables={tables}
                defaultSection={data?.section_scope || "MAIN"}
                t={t}
                darkMode={darkMode}
                busy={busy}
                offline={offline}
                onTaskAction={handleTaskAction}
                onCreateTask={handleCreateTask}
              />
            )}

            {tab === "floor" && <ServerFloorMiniView tables={tables} t={t} darkMode={darkMode} />}

            {tab === "profile" && (
              <ServerProfilePanel
                displayName={identity?.display_name || "Staff"}
                role={identity?.role || data?.actor_role || "server"}
                outletName={data?.outlet.name || ""}
                sectionScope={data?.section_scope || null}
                shiftName={data?.current_shift?.name || "Dinner"}
                lastSyncedAt={lastSyncedAt}
                darkMode={darkMode}
                locale={locale}
                t={t}
                onToggleDarkMode={() => setDarkMode((d) => !d)}
                onChangeLocale={setLocale}
                onSignOut={() => void handleSignOut()}
              />
            )}
          </>
        )}
      </main>

      {/* Dedicated Mobile Bottom Navigation: My Tables / Tasks / Floor / Profile */}
      <nav
        aria-label="Server mobile navigation"
        className={`fixed inset-x-0 bottom-0 z-40 grid h-16 grid-cols-4 border-t px-1 shadow-panel ${navCls}`}
      >
        {(
          [
            ["tables", t.myTables, LayoutGrid],
            ["tasks", t.tasks, CheckSquare],
            ["floor", t.floor, MapIcon],
            ["profile", t.profile, User],
          ] as const
        ).map(([id, label, Icon]) => {
          const active = tab === id;
          return (
            <button
              key={id}
              type="button"
              aria-current={active ? "page" : undefined}
              data-testid={`server-nav-${id}`}
              onClick={() => setTab(id)}
              className={`flex min-h-[48px] flex-col items-center justify-center gap-0.5 text-[11px] font-semibold ${
                active ? "text-brand-600" : darkMode ? "text-slate-400" : "text-tp-muted"
              }`}
            >
              <Icon className="h-5 w-5" aria-hidden="true" />
              <span>{label}</span>
            </button>
          );
        })}
      </nav>
    </div>
  );
}

export default function ServerSectionPage() {
  return (
    <ToastProvider>
      <ServerWorkspaceInner />
    </ToastProvider>
  );
}
