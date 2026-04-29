"use client";

import Link from "next/link";

const modules = [
  { id: "overview", label: "Overview", href: "" },
  { id: "discovery-lab", label: "Discovery Lab", href: "discovery-lab" },
  { id: "literature", label: "Literature", href: "literature" },
  { id: "novelty", label: "Novelty", href: "novelty" },
  { id: "datasets", label: "Datasets", href: "datasets" },
  { id: "imaging", label: "Imaging", href: "imaging" },
  { id: "experiment-design", label: "Experiments", href: "experiment-design" },
  { id: "reports", label: "Reports", href: "reports" },
];

export function WorkspaceNav({ workspaceId, active }: { workspaceId: string; active: string }) {
  return (
    <nav className="mt-6 flex gap-2 overflow-x-auto rounded-2xl border border-slate-800 bg-slate-900/70 p-2 text-sm">
      {modules.map((item) => {
        const href = item.href ? `/workspaces/${workspaceId}/${item.href}` : `/workspaces/${workspaceId}`;
        const isActive = active === item.id;
        return (
          <Link
            className={`whitespace-nowrap rounded-xl px-3 py-2 ${
              isActive ? "bg-cyan-300 text-slate-950" : "text-slate-300 hover:bg-slate-800"
            }`}
            href={href}
            key={item.id}
          >
            {item.label}
          </Link>
        );
      })}
    </nav>
  );
}
