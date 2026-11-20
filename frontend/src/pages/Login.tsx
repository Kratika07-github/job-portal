import { useState, type FormEvent } from "react";

import { login, signup, type User } from "../api";

const input = "min-h-11 box-border px-3 border border-[#D0D5DD] rounded-lg text-sm bg-white";

/** Sign in, or create an account with email and password. */
export default function LoginPage({ onSignedIn }: { onSignedIn: (user: User) => void }) {
  const [mode, setMode] = useState<"login" | "signup">("login");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const user = mode === "login" ? await login(email, password) : await signup(email, password, name);
      onSignedIn(user);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const tab = (on: boolean) =>
    `flex-1 min-h-11 rounded-lg text-sm font-semibold cursor-pointer border-0 ${on ? "bg-white text-ink shadow-sm" : "bg-transparent text-muted"}`;

  return (
    <main className="min-h-screen bg-canvas flex items-center justify-center px-4 py-10">
      <div className="w-full max-w-[400px] flex flex-col gap-6">
        <div className="flex items-center gap-2.5 justify-center">
          <div aria-hidden="true" className="w-9 h-9 rounded-lg bg-brand text-white flex items-center justify-center font-display font-bold">
            Z
          </div>
          <div className="flex flex-col">
            <span className="font-display font-semibold text-base">Ziventra</span>
            <span className="text-xs text-muted">Job Intelligence</span>
          </div>
        </div>

        <section aria-labelledby="auth-title" className="bg-white border border-line rounded-xl p-6 flex flex-col gap-5">
          <h1 id="auth-title" className="m-0 font-display text-[22px] font-semibold tracking-tight">
            {mode === "login" ? "Sign in" : "Create your account"}
          </h1>

          <div role="tablist" aria-label="Sign in or create account" className="flex gap-1 p-1 rounded-xl bg-[#F2F4F7]">
            <button type="button" role="tab" aria-selected={mode === "login"} onClick={() => { setMode("login"); setError(null); }} className={tab(mode === "login")}>
              Sign in
            </button>
            <button type="button" role="tab" aria-selected={mode === "signup"} onClick={() => { setMode("signup"); setError(null); }} className={tab(mode === "signup")}>
              Create account
            </button>
          </div>

          <form onSubmit={submit} className="flex flex-col gap-4" noValidate>
            {mode === "signup" ? (
              <div className="flex flex-col gap-1.5">
                <label htmlFor="name" className="text-[13px] font-medium text-body">Name <span className="font-normal text-muted">(optional)</span></label>
                <input id="name" autoComplete="name" value={name} onChange={(e) => setName(e.target.value)} className={input} />
              </div>
            ) : null}
            <div className="flex flex-col gap-1.5">
              <label htmlFor="email" className="text-[13px] font-medium text-body">Email</label>
              <input id="email" type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} className={input} />
            </div>
            <div className="flex flex-col gap-1.5">
              <label htmlFor="password" className="text-[13px] font-medium text-body">Password</label>
              <input
                id="password"
                type="password"
                autoComplete={mode === "login" ? "current-password" : "new-password"}
                required
                minLength={8}
                aria-describedby={mode === "signup" ? "pw-hint" : undefined}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className={input}
              />
              {mode === "signup" ? <span id="pw-hint" className="text-xs text-muted">At least 8 characters.</span> : null}
            </div>

            {error ? (
              <p role="alert" className="m-0 p-3 rounded-lg bg-[#FEF3F2] border border-[#FECDCA] text-[#B42318] text-sm">{error}</p>
            ) : null}

            <button
              type="submit"
              disabled={busy || !email || !password}
              className="min-h-11 rounded-lg bg-brand text-white text-sm font-semibold border-0 cursor-pointer hover:bg-brand-dark disabled:opacity-60 disabled:cursor-not-allowed"
            >
              {busy ? "Please wait…" : mode === "login" ? "Sign in" : "Create account"}
            </button>
          </form>
        </section>
      </div>
    </main>
  );
}
