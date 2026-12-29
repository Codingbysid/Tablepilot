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
      <main className="mx-auto flex max-w-4xl flex-col gap-8 px-4 py-12 sm:px-6">
        <header className="space-y-3 border-b border-stone-200 pb-6">
          <p className="text-xs font-semibold uppercase tracking-wider text-brand-700">
            Restaurant Operations Platform
          </p>
          <h1 className="text-3xl font-bold tracking-tight text-stone-900">
            TablePilot AI
          </h1>
          <p className="max-w-2xl text-sm text-stone-600">
            Capacity-protected reservations, live host floor command centre, queue
            fairness enforcement, and end-of-service reconciliation backed by
            atomic PostgreSQL transactions.
          </p>
        </header>

        <section aria-labelledby="primary-heading" className="grid gap-4 sm:grid-cols-2">
          <Link
            href="/staff/login"
            className="flex min-h-[128px] flex-col justify-between rounded-xl border border-brand-200 bg-white p-6 shadow-sm transition hover:border-brand-600"
          >
            <div>
              <span className="inline-block rounded-full bg-brand-100 px-2.5 py-0.5 text-xs font-medium text-brand-800">
                Operations
              </span>
              <h2 id="primary-heading" className="mt-2 text-lg font-semibold text-stone-900">
                Staff Sign-In
              </h2>
              <p className="mt-1 text-xs text-stone-600">
                Access your live floor workspace, reservations timeline, waitlist,
                server mobile view, and owner analytics.
              </p>
            </div>
            <span className="mt-4 text-xs font-semibold text-brand-700">
              Sign in →
            </span>
          </Link>

          <Link
            href="/staff/onboarding"
            className="flex min-h-[128px] flex-col justify-between rounded-xl border border-stone-200 bg-white p-6 shadow-sm transition hover:border-brand-600"
          >
            <div>
              <span className="inline-block rounded-full bg-stone-100 px-2.5 py-0.5 text-xs font-medium text-stone-800">
                New Restaurant
              </span>
              <h2 className="mt-2 text-lg font-semibold text-stone-900">
                Restaurant Onboarding
              </h2>
              <p className="mt-1 text-xs text-stone-600">
                Configure your floor plan, service shifts, seating policies, and
                staff roles with our guided pre-activation checklist.
              </p>
            </div>
            <span className="mt-4 text-xs font-semibold text-brand-700">
              Start onboarding →
            </span>
          </Link>
        </section>

        <section aria-labelledby="guest-links-heading" className="space-y-2 border-t border-stone-200 pt-6">
          <h2 id="guest-links-heading" className="text-sm font-semibold text-stone-700">
            Guest Booking Links
          </h2>
          <div className="flex flex-wrap gap-3 text-xs">
            <Link
              href="/book/blr-01"
              className="rounded-lg border border-stone-200 bg-white px-3 py-2 font-medium text-stone-700 hover:border-brand-600"
            >
              Book Banyan Courtyard
            </Link>
            <Link
              href="/queue/blr-01"
              className="rounded-lg border border-stone-200 bg-white px-3 py-2 font-medium text-stone-700 hover:border-brand-600"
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
      <header className="space-y-2 border-b border-stone-200 pb-6">
        <p className="text-xs font-semibold uppercase tracking-wider text-brand-700">
          Local Demo Environment · Synthetic Data
        </p>
        <h1 className="text-3xl font-bold tracking-tight text-stone-900">
          TablePilot AI
        </h1>
        <p className="max-w-2xl text-sm text-stone-600">
          Capacity-protected reservations, live host floor view, QR waitlist, and
          section staffing intelligence. Every booking and walk-in decision passes
          through one PostgreSQL transaction protocol.
        </p>
      </header>

      <section aria-labelledby="staff-heading" className="space-y-3">
        <h2 id="staff-heading" className="text-lg font-semibold text-stone-900">
          Staff Console
        </h2>
        <div className="grid gap-4 sm:grid-cols-2">
          <Link
            href="/staff/login"
            className="flex min-h-[112px] flex-col justify-between rounded-xl border border-brand-200 bg-white p-5 shadow-sm transition hover:border-brand-600"
          >
            <div>
              <span className="inline-block rounded-full bg-brand-100 px-2.5 py-0.5 text-xs font-medium text-brand-800">
                Operations
              </span>
              <h3 className="mt-2 text-base font-semibold text-stone-900">
                Staff Sign-In
              </h3>
              <p className="mt-1 text-xs text-stone-600">
                Host floor command centre, reservations timeline, waitlist, server
                mobile view, and owner analytics.
              </p>
            </div>
            <span className="mt-3 text-xs font-semibold text-brand-700">
              Open staff login →
            </span>
          </Link>

          <Link
            href="/staff/onboarding"
            className="flex min-h-[112px] flex-col justify-between rounded-xl border border-stone-200 bg-white p-5 shadow-sm transition hover:border-brand-600"
          >
            <div>
              <span className="inline-block rounded-full bg-stone-100 px-2.5 py-0.5 text-xs font-medium text-stone-800">
                Setup
              </span>
              <h3 className="mt-2 text-base font-semibold text-stone-900">
                Restaurant Onboarding
              </h3>
              <p className="mt-1 text-xs text-stone-600">
                Set up floor plan, service shifts, policies, and team accounts.
              </p>
            </div>
            <span className="mt-3 text-xs font-semibold text-brand-700">
              Start onboarding →
            </span>
          </Link>
        </div>
      </section>

      <section aria-labelledby="guest-heading" className="space-y-3">
        <h2 id="guest-heading" className="text-lg font-semibold text-stone-900">
          Guest Flows (Mobile-first, 360px+)
        </h2>
        <div className="grid gap-4 sm:grid-cols-2">
          <Link
            href="/book/blr-01"
            className="flex min-h-[112px] flex-col justify-between rounded-xl border border-stone-200 bg-white p-5 shadow-sm transition hover:border-brand-600"
          >
            <div>
              <span className="inline-block rounded-full bg-brand-100 px-2.5 py-0.5 text-xs font-medium text-brand-800">
                BLR-01 · Reservations
              </span>
              <h3 className="mt-2 text-base font-semibold text-stone-900">
                Book Banyan Courtyard
              </h3>
              <p className="mt-1 text-xs text-stone-600">
                Search live availability, protect step-free access separately from
                preferences, hold for 3 minutes, and manage privately.
              </p>
            </div>
            <span className="mt-3 text-xs font-semibold text-brand-700">
              Open booking flow →
            </span>
          </Link>

          <Link
            href="/queue/blr-01"
            className="flex min-h-[112px] flex-col justify-between rounded-xl border border-stone-200 bg-white p-5 shadow-sm transition hover:border-brand-600"
          >
            <div>
              <span className="inline-block rounded-full bg-amber-100 px-2.5 py-0.5 text-xs font-medium text-amber-900">
                BLR-01 · QR Waitlist
              </span>
              <h3 className="mt-2 text-base font-semibold text-stone-900">
                Join Walk-in Waitlist
              </h3>
              <p className="mt-1 text-xs text-stone-600">
                Get an honest wait range with explanation, acknowledge ready offers,
                and leave anytime.
              </p>
            </div>
            <span className="mt-3 text-xs font-semibold text-brand-700">
              Open QR waitlist →
            </span>
          </Link>
        </div>
      </section>
    </main>
  );
}
