"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { AdminGate } from "@/components/admin/AdminGate";
import { clearToken } from "@/lib/admin";

/**
 * Control-room shell (ADR 027): the authenticated frame around every
 * admin page - nav, sign-out, the glass-box identity on the design
 * tokens. /admin/login lives outside this route group.
 */

const NAV = [
  { href: "/admin", label: "Overview" },
  { href: "/admin/search", label: "Search" },
  { href: "/admin/index", label: "Index" },
  { href: "/admin/crawl", label: "Crawl" },
  { href: "/admin/documents", label: "Documents" },
  { href: "/admin/evaluation", label: "Evaluation" },
  { href: "/admin/lab", label: "Search Lab" },
  { href: "/admin/config", label: "Configuration" },
];

export default function ControlRoomLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  const pathname = usePathname();
  const router = useRouter();

  return (
    <AdminGate>
      <div className="mx-auto flex w-full max-w-6xl flex-col gap-4 px-4 py-6 sm:px-6">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <nav aria-label="Control room" className="flex flex-wrap gap-1">
            {NAV.map((item) => {
              const active =
                item.href === "/admin" ? pathname === "/admin" : pathname.startsWith(item.href);
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  aria-current={active ? "page" : undefined}
                  className={
                    active
                      ? "rounded-md bg-accent-soft px-2.5 py-1 text-xs font-semibold text-accent-text"
                      : "rounded-md px-2.5 py-1 text-xs text-ink-muted hover:bg-surface hover:text-ink"
                  }
                >
                  {item.label}
                </Link>
              );
            })}
          </nav>
          <button
            type="button"
            onClick={() => {
              clearToken();
              router.replace("/admin/login");
            }}
            className="rounded-md px-2.5 py-1 text-xs text-ink-muted hover:text-ink"
          >
            Sign out
          </button>
        </div>
        {children}
      </div>
    </AdminGate>
  );
}
