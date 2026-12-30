import Link from "next/link";

async function getDemoEnabled(): Promise<boolean> {
  const base =
    process.env.API_BASE_URL ||
    (process.env.NEXT_PUBLIC_API_URL?.startsWith("http")
      ? process.env.NEXT_PUBLIC_API_URL
      : null);
  if (!base) {
    return process.env.NODE_ENV !== "production";
  }
  try {
    const res = await fetch(`${base.replace(/\/$/, "")}/health`, {
      cache: "no-store",
      signal: AbortSignal.timeout(2500),
    });
    if (!res.ok) return false;
    const data = (await res.json()) as { demo_features_enabled?: boolean };
    return Boolean(data.demo_features_enabled);
  } catch {
    return false;
  }
}

export const dynamic = "force-dynamic";

export default async function HomePage() {
  const demoEnabled = await getDemoEnabled();

  if (!demoEnabled) {
    return (
      <main className="mx-auto flex min-h-screen max-w-4xl flex-col justify-center gap-8 px-4 py-12 sm:px-6">
        <header className="space-y-3 border-b border-white/10 pb-6">
          <div className="flex items-center gap-2.5">
            <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-[#a3ff52] text-xs font-bold text-[#090c10]">
              TP
            </span>
            <p className="text-xs font-semibold uppercase tracking-wider text-[#a3ff52]">
              Restaurant Operations Platform
            </p>
          </div>
          <h1 className="text-3xl font-bold tracking-tight text-slate-100">
            TablePilot <span className="text-[#a3ff52]">AI</span>
          </h1>
          <p className="max-w-2xl text-sm text-slate-400">
            Capacity-protected reservations, live host floor command centre, queue
            fairness enforcement, and end-of-service reconciliation backed by
            atomic PostgreSQL transactions.
          </p>
        </header>

        <section aria-labelledby="primary-heading" className="grid gap-4 sm:grid-cols-2">
          <Link
            href="/staff/login"
            className="tp-card flex min-h-[136px] flex-col justify-between p-6 transition hover:border-[#a3ff52]/45 hover:bg-[#141b24]"
          >
            <div>
              <span className="inline-block rounded-full border border-[#a3ff52]/30 bg-[#a3ff52]/10 px-2.5 py-0.5 text-xs font-medium text-[#a3ff52]">
                Operations
              </span>
              <h2 id="primary-heading" className="mt-2.5 text-lg font-semibold text-slate-100">
                Staff Sign-In
              </h2>
              <p className="mt-1 text-xs text-slate-400">
                Access your live floor workspace, reservations timeline, waitlist,
                server mobile view, and owner analytics.
              </p>
            </div>
            <span className="mt-4 text-xs font-semibold text-[#a3ff52]">
              Sign in →
            </span>
          </Link>

          <Link
            href="/staff/onboarding"
            className="tp-card flex min-h-[136px] flex-col justify-between p-6 transition hover:border-white/25 hover:bg-[#141b24]"
          >
            <div>
              <span className="inline-block rounded-full border border-white/15 bg-white/[0.06] px-2.5 py-0.5 text-xs font-medium text-slate-300">
                New Restaurant
              </span>
              <h2 className="mt-2.5 text-lg font-semibold text-slate-100">
                Restaurant Onboarding
              </h2>
              <p className="mt-1 text-xs text-slate-400">
                Configure your floor plan, service shifts, seating policies, and
                staff roles with our guided pre-activation checklist.
              </p>
            </div>
            <span className="mt-4 text-xs font-semibold text-slate-200">
              Start onboarding →
            </span>
          </Link>
        </section>

        <section aria-labelledby="guest-links-heading" className="space-y-2 border-t border-white/10 pt-6">
          <h2 id="guest-links-heading" className="text-sm font-semibold text-slate-300">
            Guest Booking Links
          </h2>
          <div className="flex flex-wrap gap-3 text-xs">
            <Link
              href="/book/blr-01"
              className="tp-btn-ghost rounded-lg px-3.5 py-2 font-medium"
            >
              Book Banyan Courtyard
            </Link>
            <Link
              href="/queue/blr-01"
              className="tp-btn-ghost rounded-lg px-3.5 py-2 font-medium"
            >
              Walk-in Waitlist
            </Link>
          </div>
        </section>
      </main>
    );
  }

  return (
    <main className="mx-auto flex max-w-4xl flex-col gap-8 px-4 py-10 sm:px-6">
      <header className="space-y-2.5 border-b border-white/10 pb-6">
        <div className="flex items-center gap-2.5">
          <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-[#a3ff52] text-xs font-bold text-[#090c10]">
            TP
          </span>
          <p className="text-xs font-semibold uppercase tracking-wider text-[#a3ff52]">
            Local Demo Environment · Synthetic Data
          </p>
        </div>
        <h1 className="text-3xl font-bold tracking-tight text-slate-100">
          TablePilot <span className="text-[#a3ff52]">AI</span>
        </h1>
        <p className="max-w-2xl text-sm text-slate-400">
          Capacity-protected reservations, live host floor view, QR waitlist, and
          section staffing intelligence. Every booking and walk-in decision passes
          through one PostgreSQL transaction protocol.
        </p>
      </header>

      <section aria-labelledby="staff-heading" className="space-y-3">
        <h2 id="staff-heading" className="text-lg font-semibold text-slate-100">
          Staff Console
        </h2>
        <div className="grid gap-4 sm:grid-cols-2">
          <Link
            href="/staff/login"
            className="tp-card flex min-h-[120px] flex-col justify-between p-5 transition hover:border-[#a3ff52]/45 hover:bg-[#141b24]"
          >
            <div>
              <span className="inline-block rounded-full border border-[#a3ff52]/30 bg-[#a3ff52]/10 px-2.5 py-0.5 text-xs font-medium text-[#a3ff52]">
                Operations
              </span>
              <h3 className="mt-2 text-base font-semibold text-slate-100">
                Staff Sign-In
              </h3>
              <p className="mt-1 text-xs text-slate-400">
                Host floor command centre, reservations timeline, waitlist, server
                mobile view, and owner analytics.
              </p>
            </div>
            <span className="mt-3 text-xs font-semibold text-[#a3ff52]">
              Open staff login →
            </span>
          </Link>

          <Link
            href="/staff/onboarding"
            className="tp-card flex min-h-[120px] flex-col justify-between p-5 transition hover:border-white/25 hover:bg-[#141b24]"
          >
            <div>
              <span className="inline-block rounded-full border border-white/15 bg-white/[0.06] px-2.5 py-0.5 text-xs font-medium text-slate-300">
                Setup
              </span>
              <h3 className="mt-2 text-base font-semibold text-slate-100">
                Restaurant Onboarding
              </h3>
              <p className="mt-1 text-xs text-slate-400">
                Set up floor plan, service shifts, policies, and team accounts.
              </p>
            </div>
            <span className="mt-3 text-xs font-semibold text-slate-200">
              Start onboarding →
            </span>
          </Link>
        </div>
      </section>

      <section aria-labelledby="guest-heading" className="space-y-3">
        <h2 id="guest-heading" className="text-lg font-semibold text-slate-100">
          Guest Flows (Mobile-first, 360px+)
        </h2>
        <div className="grid gap-4 sm:grid-cols-2">
          <Link
            href="/book/blr-01"
            className="tp-card flex min-h-[120px] flex-col justify-between p-5 transition hover:border-emerald-400/40 hover:bg-[#141b24]"
          >
            <div>
              <span className="inline-block rounded-full border border-emerald-400/35 bg-emerald-500/12 px-2.5 py-0.5 text-xs font-medium text-emerald-300">
                BLR-01 · Reservations
              </span>
              <h3 className="mt-2 text-base font-semibold text-slate-100">
                Book Banyan Courtyard
              </h3>
              <p className="mt-1 text-xs text-slate-400">
                Search live availability, protect step-free access separately from
                preferences, hold for 3 minutes, and manage privately.
              </p>
            </div>
            <span className="mt-3 text-xs font-semibold text-emerald-300">
              Open booking flow →
            </span>
          </Link>

          <Link
            href="/queue/blr-01"
            className="tp-card flex min-h-[120px] flex-col justify-between p-5 transition hover:border-amber-400/40 hover:bg-[#141b24]"
          >
            <div>
              <span className="inline-block rounded-full border border-amber-400/35 bg-amber-500/12 px-2.5 py-0.5 text-xs font-medium text-amber-300">
                BLR-01 · QR Waitlist
              </span>
              <h3 className="mt-2 text-base font-semibold text-slate-100">
                Join Walk-in Waitlist
              </h3>
              <p className="mt-1 text-xs text-slate-400">
                Get an honest wait range with explanation, acknowledge ready offers,
                and leave anytime.
              </p>
            </div>
            <span className="mt-3 text-xs font-semibold text-amber-300">
              Open QR waitlist →
            </span>
          </Link>
        </div>
      </section>
    </main>
  );
}
