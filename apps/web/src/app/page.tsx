import Link from "next/link";

export default function HomePage() {
  return (
    <main className="mx-auto flex max-w-4xl flex-col gap-8 px-4 py-10 sm:px-6">
      <header className="space-y-2 border-b border-stone-200 pb-6">
        <p className="text-xs font-semibold uppercase tracking-wider text-brand-700">
          Synthetic Bengaluru Pilot · Demo Data Only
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

          <Link
            href="/book/blr-03"
            className="flex min-h-[112px] flex-col justify-between rounded-xl border border-stone-200 bg-white p-5 shadow-sm transition hover:border-brand-600"
          >
            <div>
              <span className="inline-block rounded-full bg-brand-100 px-2.5 py-0.5 text-xs font-medium text-brand-800">
                BLR-03 · Reservations
              </span>
              <h3 className="mt-2 text-base font-semibold text-stone-900">
                Book The Garden Social
              </h3>
              <p className="mt-1 text-xs text-stone-600">
                40-table, 150-seat dinner service with live availability across Main,
                Rooftop, Outdoor Garden, and Private Dining.
              </p>
            </div>
            <span className="mt-3 text-xs font-semibold text-brand-700">
              Open BLR-03 booking →
            </span>
          </Link>

          <Link
            href="/queue/blr-03"
            className="flex min-h-[112px] flex-col justify-between rounded-xl border border-stone-200 bg-white p-5 shadow-sm transition hover:border-brand-600"
          >
            <div>
              <span className="inline-block rounded-full bg-amber-100 px-2.5 py-0.5 text-xs font-medium text-amber-900">
                BLR-03 · QR Waitlist
              </span>
              <h3 className="mt-2 text-base font-semibold text-stone-900">
                Join Garden Social Waitlist
              </h3>
              <p className="mt-1 text-xs text-stone-600">
                Guest wait ranges, ready-offer acknowledgement, and private status for
                the 40-table restaurant.
              </p>
            </div>
            <span className="mt-3 text-xs font-semibold text-brand-700">
              Open BLR-03 waitlist →
            </span>
          </Link>
        </div>
      </section>

      <section aria-labelledby="staff-heading" className="space-y-3">
        <h2 id="staff-heading" className="text-lg font-semibold text-stone-900">
          Team & Operations Portal
        </h2>
        <div className="grid gap-4 sm:grid-cols-2">
          <Link
            href="/staff/login"
            className="flex min-h-[104px] flex-col justify-between rounded-xl border border-stone-200 bg-white p-5 shadow-sm transition hover:border-brand-600"
          >
            <div>
              <h3 className="text-base font-semibold text-stone-900">
                Demo Staff Sign-In
              </h3>
              <p className="mt-1 text-xs text-stone-600">
                Switch between BLR-01, isolated BLR-02, and BLR-03 The Garden Social
                as Host, Server, Cleaner, Manager, or Owner.
              </p>
            </div>
            <span className="mt-3 text-xs font-semibold text-brand-700">
              Sign in (non-production only) →
            </span>
          </Link>

          <Link
            href="/book/blr-02"
            className="flex min-h-[104px] flex-col justify-between rounded-xl border border-stone-200 bg-white p-5 shadow-sm transition hover:border-brand-600"
          >
            <div>
              <span className="inline-block rounded-full bg-stone-100 px-2.5 py-0.5 text-xs font-medium text-stone-700">
                BLR-02 · Isolated Outlet
              </span>
              <h3 className="mt-2 text-base font-semibold text-stone-900">
                Book Kaveri Veranda
              </h3>
              <p className="mt-1 text-xs text-stone-600">
                Identical T1–T4 labels in a separate tenant boundary for isolation
                verification.
              </p>
            </div>
            <span className="mt-3 text-xs font-semibold text-brand-700">
              Open BLR-02 booking →
            </span>
          </Link>
        </div>
      </section>
    </main>
  );
}
