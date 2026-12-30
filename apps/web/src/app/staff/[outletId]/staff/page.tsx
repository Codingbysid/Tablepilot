"use client";

import { useCallback, useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { AlertTriangle, ArrowRightLeft, Plus, Users } from "lucide-react";
import { ApiError, apiFetch, newIdempotencyKey } from "@/lib/api";
import type {
  FloorSnapshot,
  ServiceTask,
  StaffCoordinationSnapshot,
} from "@/lib/workspaceTypes";
import { ApplicationShell } from "@/components/workspace/ApplicationShell";
import type { SyncState } from "@/components/workspace/ConnectionStatus";
import { ActionButton } from "@/components/ui/ActionButton";
import { ErrorState } from "@/components/ui/ErrorState";
import { LoadingState } from "@/components/ui/LoadingState";

const INDICATOR_STYLE: Record<string, string> = {
  GREEN: "border-emerald-400/45 bg-emerald-500/12 text-emerald-200",
  AMBER: "border-amber-400/45 bg-amber-500/12 text-amber-200",
  RED: "border-rose-400/45 bg-rose-500/12 text-rose-200",
  GREY: "border-white/15 bg-[#1a2330] text-slate-300",
};

export default function StaffWorkloadPage() {
  const params = useParams<{ outletId: string }>();
  const outletId = params.outletId;

  const [snapshot, setSnapshot] = useState<FloorSnapshot | null>(null);
  const [coord, setCoord] = useState<StaffCoordinationSnapshot | null>(null);
  const [tasks, setTasks] = useState<ServiceTask[]>([]);
  const [syncState, setSyncState] = useState<SyncState>("polling");
  const [lastSyncedAt, setLastSyncedAt] = useState<string | null>(null);
  const [authRequired, setAuthRequired] = useState(false);
  const [busy, setBusy] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [infoMsg, setInfoMsg] = useState<string | null>(null);

  const [tempName, setTempName] = useState("");
  const [tempSection, setTempSection] = useState("MAIN");
  const [dismissReason, setDismissReason] = useState("Monitoring next 15 minutes");
  const [roster, setRoster] = useState<
    { user_id: string; display_name: string; role: string; active: boolean; section_scope: string | null }[]
  >([]);
  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteName, setInviteName] = useState("");
  const [inviteRole, setInviteRole] = useState("host");
  const [inviteToken, setInviteToken] = useState<string | null>(null);
  const [pendingMove, setPendingMove] = useState<{
    from_section: string;
    to_section: string;
    count: number;
    reason: string;
  } | null>(null);

  const load = useCallback(async () => {
    try {
      const fl = await apiFetch<FloorSnapshot>(`/outlets/${outletId}/context`);
      setSnapshot(fl.data);
      const sdate = fl.data.current_shift?.service_date || new Date().toISOString().slice(0, 10);
      const cr = await apiFetch<StaffCoordinationSnapshot>(
        `/outlets/${outletId}/staff-coordination?date=${sdate}`
      );
      const tk = await apiFetch<{ tasks: ServiceTask[] }>(`/outlets/${outletId}/tasks`);
      const st = await apiFetch<{
        staff: { user_id: string; display_name: string; role: string; active: boolean; section_scope: string | null }[];
      }>(`/outlets/${outletId}/staff`);
      setCoord(cr.data);
      setTasks(tk.data.tasks || []);
      setRoster(st.data.staff || []);
      if (cr.data.sections[0] && !cr.data.sections.some((s) => s.section_code === tempSection)) {
        setTempSection(cr.data.sections[0].section_code);
      }
      setAuthRequired(false);
      setSyncState("live");
      setLastSyncedAt(new Date().toISOString());
      setErrorMsg(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        setSyncState("stale");
        setAuthRequired(true);
        return;
      }
      if (err instanceof ApiError && err.status === 403) {
        setErrorMsg(err.message);
        return;
      }
      setSyncState("stale");
      setErrorMsg(err instanceof ApiError ? err.message : "Could not load staff coordination.");
    }
  }, [outletId, tempSection]);

  useEffect(() => {
    void load();
    const id = window.setInterval(() => void load(), 10000);
    return () => window.clearInterval(id);
  }, [load]);

  const actCoord = async (
    action: string,
    payload: Record<string, unknown>,
    successMsg: string,
    ifMatch?: number
  ) => {
    setBusy(true);
    setErrorMsg(null);
    setInfoMsg(null);
    try {
      await apiFetch(`/outlets/${outletId}/staff-coordination/actions`, {
        method: "POST",
        idempotencyKey: newIdempotencyKey(`sc-${action}`),
        ifMatch,
        body: JSON.stringify({
          action,
          payload: {
            service_date: coord?.service_date,
            shift_name: coord?.shift_name || "Dinner",
            ...payload,
          },
        }),
      });
      setInfoMsg(successMsg);
      await load();
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "Staff action failed.");
    } finally {
      setBusy(false);
    }
  };

  const actTask = async (taskId: string, action: string, version: number) => {
    setBusy(true);
    setErrorMsg(null);
    try {
      await apiFetch(`/outlets/${outletId}/tasks/${taskId}/actions`, {
        method: "POST",
        idempotencyKey: newIdempotencyKey(`mtk-${action}`),
        ifMatch: version,
        body: JSON.stringify({ action, payload: {} }),
      });
      await load();
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "Task action failed.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <ApplicationShell
      outletId={outletId}
      outletCode={snapshot?.outlet.code || ""}
      outletName={snapshot?.outlet.name || "Staff"}
      organizationName={snapshot?.organization_name}
      role={snapshot?.actor_role}
      localTimeIso={snapshot?.as_of_utc || null}
      shiftName={coord?.shift_name || snapshot?.current_shift?.name || "Dinner"}
      syncState={syncState}
      lastSyncedAt={lastSyncedAt}
      onRetry={() => void load()}
      alerts={snapshot?.alerts || []}
      demoFeaturesEnabled={Boolean(snapshot?.demo_features_enabled)}
      authRequired={authRequired}
      onDataChanged={() => void load()}
    >
      {!coord && !errorMsg ? (
        <LoadingState label="Loading staff coordination…" />
      ) : !coord && errorMsg ? (
        <div className="p-6">
          <ErrorState title="Staff coordination unavailable" description={errorMsg} />
        </div>
      ) : (
        <div className="mx-auto max-w-6xl space-y-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h1 className="text-xl font-bold text-tp-ink">Staff Allocation &amp; Coordination</h1>
              <p className="text-xs text-tp-muted">
                Workload budget: <strong>{coord?.points_per_server ?? "—"} pts/server</strong> ·
                Uncovered positions: <strong>{coord?.total_uncovered ?? "—"}</strong> ·
                Unassigned future demand: <strong>{coord?.unassigned_future_demand ?? "—"}</strong>
              </p>
            </div>
          </div>

          {errorMsg && <ErrorState title="Staff coordination error" description={errorMsg} />}
          {infoMsg && (
            <div role="status" className="rounded-lg border border-[#a3ff52]/30 bg-[#a3ff52]/10 p-3 text-xs font-medium text-[#a3ff52]">
              {infoMsg}
            </div>
          )}

          {/* Section Workload Map */}
          <section aria-label="Section workload map" className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {coord?.sections.map((s) => (
              <div
                key={s.section_code}
                data-testid={`coord-section-${s.section_code}`}
                className="rounded-panel border border-tp-border bg-[#0f141b] p-4 shadow-subtle space-y-2.5"
              >
                <div className="flex items-center justify-between gap-2">
                  <div>
                    <h2 className="text-sm font-bold text-tp-ink">{s.section_name}</h2>
                    <p className="text-[11px] text-tp-muted">{s.section_code}</p>
                  </div>
                  <span
                    className={`rounded-full border px-2 py-0.5 text-[10px] font-bold ${
                      INDICATOR_STYLE[s.status_indicator] || INDICATOR_STYLE.GREY
                    }`}
                  >
                    {s.status_indicator}
                  </span>
                </div>
                <div className="grid grid-cols-2 gap-1.5 text-[11px]">
                  <div>Tables: <strong>{s.active_tables}</strong></div>
                  <div>Covers: <strong>{s.seated_covers}</strong></div>
                  <div>New: <strong>{s.newly_seated}</strong></div>
                  <div>Orders: <strong>{s.awaiting_orders}</strong></div>
                  <div>Paying: <strong>{s.awaiting_payment}</strong></div>
                  <div>Cleaning: <strong>{s.cleaning_backlog}</strong></div>
                  <div>Upcoming: <strong>{s.upcoming_reservations}</strong></div>
                  <div>Load: <strong>{s.workload_points} pts</strong></div>
                </div>
                <div className="border-t border-tp-border pt-2 text-[11px] text-tp-muted">
                  Staff: <strong className="text-tp-ink">{s.assigned_servers}</strong> / req{" "}
                  <strong className="text-tp-ink">{s.required_servers}</strong> (min {s.min_coverage})
                </div>
              </div>
            ))}
          </section>

          {/* Proposed Transfers & Shortages */}
          <section className="rounded-panel border border-tp-border bg-[#0f141b] p-4 shadow-subtle space-y-3">
            <h2 className="flex items-center gap-2 text-sm font-bold text-tp-ink">
              <ArrowRightLeft className="h-4 w-4 text-[#a3ff52]" aria-hidden="true" />
              Recommendations &amp; Shortages
            </h2>

            {(coord?.proposed_moves.length || 0) === 0 ? (
              <p className="text-xs text-tp-muted">No safe surplus staff transfers available right now.</p>
            ) : (
              <div className="space-y-2">
                {coord?.proposed_moves.map((m, i) => (
                  <div
                    key={i}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[#a3ff52]/30 bg-[#a3ff52]/10 p-3 text-xs text-brand-950"
                  >
                    <span>
                      Move {m.count} server: <strong>{m.from_section} → {m.to_section}</strong> — {m.reason}
                    </span>
                    <ActionButton
                      size="sm"
                      variant="primary"
                      disabled={busy || syncState === "stale"}
                      onClick={() => setPendingMove(m)}
                    >
                      Review live transfer
                    </ActionButton>
                  </div>
                ))}
              </div>
            )}

            {pendingMove && coord && (
              <div className="rounded-lg border border-amber-400/45 bg-amber-500/12 p-3 text-xs text-amber-100" data-testid="staff-transfer-confirm">
                {(() => {
                  const from = coord.sections.find((s) => s.section_code === pendingMove.from_section);
                  const to = coord.sections.find((s) => s.section_code === pendingMove.to_section);
                  const donor = (from?.assigned_staff || []).find(
                    (s) => s.role === "server" && s.status === "ON_SHIFT" && s.eligible_donor
                  );
                  return (
                    <div className="space-y-1">
                      <p className="font-semibold">Confirm live staff transfer</p>
                      <p>Staff member: {donor?.staff_name || "Eligible server selected at apply time"}</p>
                      <p>Current section: {pendingMove.from_section}</p>
                      <p>Destination section: {pendingMove.to_section}</p>
                      <p>
                        Current coverage: {from?.assigned_servers ?? "—"} in {pendingMove.from_section},{" "}
                        {to?.assigned_servers ?? "—"} in {pendingMove.to_section}
                      </p>
                      <p>
                        Coverage after transfer: {(from?.assigned_servers ?? pendingMove.count) - pendingMove.count} in{" "}
                        {pendingMove.from_section}, {(to?.assigned_servers ?? 0) + pendingMove.count} in{" "}
                        {pendingMove.to_section}
                      </p>
                      <p>Reason: {pendingMove.reason}</p>
                      <p>Effective time: immediately after the latest roster is revalidated</p>
                      <div className="flex flex-wrap gap-2 pt-2">
                        <ActionButton
                          size="sm"
                          variant="primary"
                          disabled={busy || syncState === "stale"}
                          onClick={() => {
                            const move = pendingMove;
                            setPendingMove(null);
                            void actCoord(
                              "approve_transfer",
                              { from_section: move.from_section, to_section: move.to_section, reason: move.reason },
                              `Applied staff transfer from ${move.from_section} to ${move.to_section}.`
                            );
                          }}
                        >
                          Apply staff transfer
                        </ActionButton>
                        <ActionButton size="sm" variant="secondary" onClick={() => setPendingMove(null)}>
                          Cancel
                        </ActionButton>
                      </div>
                    </div>
                  );
                })()}
              </div>
            )}

            {(coord?.uncovered_positions.length || 0) > 0 && (
              <div className="space-y-1.5">
                {coord?.uncovered_positions.map((u, i) => (
                  <div key={i} className="flex items-center gap-2 rounded-lg border border-rose-400/35 bg-rose-500/12 p-2.5 text-xs text-rose-200">
                    <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden="true" />
                    <span>
                      <strong>{u.section_code} shortage ({u.uncovered_count})</strong> —{" "}
                      {u.reason_label || "No eligible surplus staff available to transfer"}
                    </span>
                  </div>
                ))}
              </div>
            )}

            <div className="flex flex-wrap items-center gap-2 border-t border-tp-border pt-3">
              <input
                value={dismissReason}
                onChange={(e) => setDismissReason(e.target.value)}
                aria-label="Dismiss reason"
                className="min-h-[38px] min-w-[220px] flex-1 rounded-lg border border-tp-border px-3 text-xs"
              />
              <ActionButton
                size="sm"
                variant="secondary"
                disabled={busy || syncState === "stale"}
                onClick={() =>
                  void actCoord(
                    "dismiss_recommendation",
                    { reason: dismissReason, recommendation_summary: coord?.proposed_moves || [] },
                    "Recommendation dismissed."
                  )
                }
              >
                Dismiss Recommendation
              </ActionButton>
            </div>
          </section>

          {/* Employee Roster & Live Reassignment */}
          <section className="rounded-panel border border-tp-border bg-[#0f141b] p-4 shadow-subtle space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="flex items-center gap-2 text-sm font-bold text-tp-ink">
                <Users className="h-4 w-4 text-tp-muted" aria-hidden="true" />
                Live Shift Roster ({coord?.roster.length ?? 0})
              </h2>
              <div className="flex flex-wrap items-center gap-1.5">
                <input
                  value={tempName}
                  onChange={(e) => setTempName(e.target.value)}
                  placeholder="Temp support name…"
                  aria-label="Temporary support name"
                  className="min-h-[36px] rounded-lg border border-tp-border px-2.5 text-xs"
                />
                <select
                  aria-label="Temporary support section"
                  value={tempSection}
                  onChange={(e) => setTempSection(e.target.value)}
                  className="min-h-[36px] rounded-lg border border-tp-border bg-[#0f141b] px-2 text-xs"
                >
                  {coord?.sections.map((s) => (
                    <option key={s.section_code} value={s.section_code}>
                      {s.section_code}
                    </option>
                  ))}
                </select>
                <ActionButton
                  size="sm"
                  variant="primary"
                  disabled={busy || !tempName.trim() || syncState === "stale"}
                  icon={<Plus className="h-3.5 w-3.5" aria-hidden="true" />}
                  onClick={() => {
                    void actCoord(
                      "add_temporary_support",
                      { staff_name: tempName.trim(), section_code: tempSection },
                      `Added temporary support ${tempName.trim()} to ${tempSection}.`
                    );
                    setTempName("");
                  }}
                >
                  Add Support
                </ActionButton>
              </div>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-tp-border text-tp-muted">
                  <tr>
                    <th className="py-2 pr-3">Employee</th>
                    <th className="py-2 pr-3">Role</th>
                    <th className="py-2 pr-3">Section</th>
                    <th className="py-2 pr-3">Status</th>
                    <th className="py-2 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-tp-border">
                  {coord?.roster.map((r) => (
                    <tr key={r.id}>
                      <td className="py-2 pr-3 font-semibold text-tp-ink">
                        {r.staff_name}
                        {r.reassigned_from_section && (
                          <span className="ml-1.5 text-[10px] font-normal text-violet-300">
                            (from {r.reassigned_from_section})
                          </span>
                        )}
                      </td>
                      <td className="py-2 pr-3 capitalize">{r.role}</td>
                      <td className="py-2 pr-3">
                        <select
                          aria-label={`Assign section for ${r.staff_name}`}
                          value={r.section_code}
                          disabled={busy || syncState === "stale"}
                          onChange={(e) =>
                            void actCoord(
                              "reassign_section",
                              { staff_user_id: r.staff_user_id, section_code: e.target.value },
                              `Moved ${r.staff_name} to ${e.target.value}.`,
                              r.version
                            )
                          }
                          className="rounded border border-tp-border bg-[#0f141b] px-2 py-1 text-xs"
                        >
                          {coord?.sections.map((s) => (
                            <option key={s.section_code} value={s.section_code}>
                              {s.section_code}
                            </option>
                          ))}
                        </select>
                      </td>
                      <td className="py-2 pr-3">{r.status}</td>
                      <td className="py-2 text-right">
                        <div className="inline-flex gap-1">
                          {r.active ? (
                            <>
                              <ActionButton
                                size="sm"
                                variant="secondary"
                                disabled={busy || syncState === "stale"}
                                onClick={() =>
                                  void actCoord(
                                    "mark_unavailable",
                                    { staff_user_id: r.staff_user_id },
                                    `${r.staff_name} marked unavailable.`,
                                    r.version
                                  )
                                }
                              >
                                Unavailable
                              </ActionButton>
                              <ActionButton
                                size="sm"
                                variant="secondary"
                                disabled={busy || syncState === "stale"}
                                onClick={() =>
                                  void actCoord(
                                    "end_shift",
                                    { staff_user_id: r.staff_user_id },
                                    `Ended shift for ${r.staff_name}.`,
                                    r.version
                                  )
                                }
                              >
                                End Shift
                              </ActionButton>
                            </>
                          ) : (
                            <ActionButton
                              size="sm"
                              variant="primary"
                              disabled={busy || syncState === "stale"}
                              onClick={() =>
                                void actCoord(
                                  "start_shift",
                                  { staff_user_id: r.staff_user_id },
                                  `Started shift for ${r.staff_name}.`,
                                  r.version
                                )
                              }
                            >
                              Start Shift
                            </ActionButton>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          <section className="rounded-panel border border-tp-border bg-[#0f141b] p-4 shadow-subtle space-y-3">
            <h2 className="text-sm font-bold text-tp-ink">Outlet roster and invitations</h2>
            <p className="text-xs text-tp-muted">
              Deactivating a staff member revokes outlet access on the next request. Invitations
              require a password of at least 8 characters when accepted.
            </p>
            <form
              className="grid gap-2 sm:grid-cols-4"
              onSubmit={async (e) => {
                e.preventDefault();
                setBusy(true);
                setErrorMsg(null);
                try {
                  const res = await apiFetch<{ invitation_token: string }>(
                    `/outlets/${outletId}/staff/invitations`,
                    {
                      method: "POST",
                      body: JSON.stringify({
                        email: inviteEmail,
                        display_name: inviteName,
                        role: inviteRole,
                      }),
                    }
                  );
                  setInviteToken(res.data.invitation_token);
                  setInfoMsg(`Invitation created for ${inviteName}. Share the token privately.`);
                  await load();
                } catch (err) {
                  setErrorMsg(err instanceof ApiError ? err.message : "Could not create invitation.");
                } finally {
                  setBusy(false);
                }
              }}
            >
              <input
                required
                value={inviteName}
                onChange={(e) => setInviteName(e.target.value)}
                placeholder="Display name"
                className="min-h-[40px] rounded-lg border border-tp-border px-3 text-xs"
              />
              <input
                required
                type="email"
                value={inviteEmail}
                onChange={(e) => setInviteEmail(e.target.value)}
                placeholder="Email"
                className="min-h-[40px] rounded-lg border border-tp-border px-3 text-xs"
              />
              <select
                value={inviteRole}
                onChange={(e) => setInviteRole(e.target.value)}
                className="min-h-[40px] rounded-lg border border-tp-border px-3 text-xs"
              >
                <option value="host">Host</option>
                <option value="captain">Captain</option>
                <option value="server">Server</option>
                <option value="cleaner">Cleaner</option>
                <option value="manager">Manager</option>
              </select>
              <ActionButton type="submit" size="sm" variant="primary" disabled={busy}>
                Invite staff
              </ActionButton>
            </form>
            {inviteToken && (
              <p className="break-all rounded-lg bg-tp-subtle p-2 text-[11px] text-tp-ink">
                Invitation token: {inviteToken}
              </p>
            )}
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-tp-border text-tp-muted">
                    <th className="py-2 pr-3">Name</th>
                    <th className="py-2 pr-3">Role</th>
                    <th className="py-2 pr-3">Section</th>
                    <th className="py-2">Status</th>
                  </tr>
                </thead>
                <tbody>
                  {roster.map((member) => (
                    <tr key={member.user_id} className="border-b border-tp-border last:border-0">
                      <td className="py-2 pr-3 font-medium text-tp-ink">{member.display_name}</td>
                      <td className="py-2 pr-3">{member.role}</td>
                      <td className="py-2 pr-3">{member.section_scope || "—"}</td>
                      <td className="py-2">
                        {member.active ? (
                          <ActionButton
                            size="sm"
                            variant="secondary"
                            disabled={busy}
                            onClick={async () => {
                              setBusy(true);
                              try {
                                await apiFetch(`/outlets/${outletId}/staff/deactivate`, {
                                  method: "POST",
                                  body: JSON.stringify({ user_id: member.user_id }),
                                });
                                await load();
                              } catch (err) {
                                setErrorMsg(
                                  err instanceof ApiError ? err.message : "Could not deactivate staff."
                                );
                              } finally {
                                setBusy(false);
                              }
                            }}
                          >
                            Deactivate
                          </ActionButton>
                        ) : (
                          "Inactive"
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          {/* Active Service Tasks */}
          <section className="rounded-panel border border-tp-border bg-[#0f141b] p-4 shadow-subtle space-y-2.5">
            <h2 className="text-sm font-bold text-tp-ink">Active Service Tasks ({tasks.length})</h2>
            {tasks.length === 0 ? (
              <p className="text-xs text-tp-muted">No open service tasks.</p>
            ) : (
              <div className="grid gap-2 sm:grid-cols-2">
                {tasks.map((tk) => (
                  <div key={tk.id} className="flex items-center justify-between gap-2 rounded-lg border border-tp-border p-3 text-xs">
                    <div className="min-w-0">
                      <p className="truncate font-semibold text-tp-ink">
                        {tk.title} {tk.table_label ? `(${tk.table_label})` : ""}
                      </p>
                      <p className="text-[11px] text-tp-muted">
                        {tk.section_code} · {tk.priority} · {tk.status}
                        {tk.assigned_to_name ? ` · ${tk.assigned_to_name}` : ""}
                      </p>
                    </div>
                    <ActionButton
                      size="sm"
                      variant="primary"
                      disabled={busy || syncState === "stale"}
                      onClick={() => void actTask(tk.id, "complete", tk.version)}
                    >
                      Done
                    </ActionButton>
                  </div>
                ))}
              </div>
            )}
          </section>
        </div>
      )}
    </ApplicationShell>
  );
}
