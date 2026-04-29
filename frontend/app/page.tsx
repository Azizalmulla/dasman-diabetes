import Link from "next/link";

import { Button } from "@/components/ui";

export default function HomePage() {
  return (
    <main className="flex min-h-screen items-center justify-center bg-surface px-6 py-20">
      <section className="w-full max-w-md">
        <p className="text-xs font-medium uppercase tracking-wider text-text-muted">
          Diabetes AI Scientist Workstation
        </p>
        <h1 className="mt-3 text-3xl font-semibold text-text">
          A research workstation for diabetes discovery.
        </h1>
        <p className="mt-3 text-sm text-text-secondary">
          Hypothesis generation, literature intelligence, novelty checks, dataset and
          imaging analysis, study design, and reports — in one workspace.
        </p>
        <div className="mt-8 flex gap-2">
          <Link href="/login">
            <Button>Sign in</Button>
          </Link>
          <Link href="/register">
            <Button variant="secondary">Register</Button>
          </Link>
        </div>
      </section>
    </main>
  );
}
