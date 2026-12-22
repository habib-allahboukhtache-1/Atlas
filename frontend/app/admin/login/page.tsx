"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { setToken } from "@/lib/admin";

/**
 * Control-room login (ADR 027): paste one of the bearer tokens the API
 * operator configured (ATLAS_API__ADMIN_TOKEN = operator,
 * ATLAS_API__ADMIN_READ_TOKEN = viewer). The token is the session and
 * lives in sessionStorage only - it dies with the tab.
 */
export default function AdminLoginPage() {
  const router = useRouter();
  const [token, setTokenValue] = useState("");
  const [error, setError] = useState<string | null>(null);

  function submit(event: React.FormEvent) {
    event.preventDefault();
    const trimmed = token.trim();
    if (!trimmed) {
      setError("Paste an admin token first.");
      return;
    }
    setToken(trimmed);
    router.push("/admin");
  }

  return (
    <div className="mx-auto flex min-h-[calc(100dvh-8rem)] w-full max-w-sm flex-col justify-center px-4">
      <div className="glass rounded-xl p-6">
        <p className="font-mono text-xs tracking-[0.3em] text-ink-faint">ATLAS</p>
        <h1 className="mt-2 text-xl font-semibold tracking-tight text-ink">
          Control room
        </h1>
        <p className="mt-1 text-sm text-ink-muted">
          Every number inside is real system data. Sign in with an admin
          token.
        </p>
        <form onSubmit={submit} className="mt-5 flex flex-col gap-3">
          <label className="flex flex-col gap-1 text-xs text-ink-muted">
            Admin token
            <input
              type="password"
              value={token}
              onChange={(event) => {
                setTokenValue(event.target.value);
                setError(null);
              }}
              autoFocus
              autoComplete="off"
              placeholder="Bearer token from the deployment"
              className="glass rounded-md px-3 py-2 font-mono text-sm text-ink placeholder:text-ink-faint"
            />
          </label>
          {error && (
            <p className="text-xs text-error" role="alert">
              {error}
            </p>
          )}
          <button
            type="submit"
            className="rounded-md bg-accent-soft px-3 py-2 text-sm font-medium text-accent-text"
          >
            Open the control room
          </button>
        </form>
        <p className="mt-4 font-mono text-[11px] leading-relaxed text-ink-faint">
          Tokens come from the deployment environment
          (ATLAS_API__ADMIN_TOKEN = operator,
          ATLAS_API__ADMIN_READ_TOKEN = viewer). They are kept in
          sessionStorage for this tab only.
        </p>
      </div>
    </div>
  );
}
