import { useState, type FormEvent } from "react";

import { forgotPassword, login, signup, type User } from "../api";
import { Alert, AuthShell, Field, inputClass, linkButton, PasswordInput, PasswordStrength, primaryButton } from "../components/auth";

type Mode = "login" | "signup" | "forgot";

const TITLES: Record<Mode, { title: string; subtitle: string }> = {
  login: { title: "Welcome back", subtitle: "Sign in to see the latest jobs and target companies." },
  signup: { title: "Create your account", subtitle: "Takes a minute. You can start browsing jobs right away." },
  forgot: { title: "Forgot your password?", subtitle: "Enter your email and we will send you a link to choose a new one." },
};

/** Sign in, create an account, or ask for a password reset link. */
export default function LoginPage({ onSignedIn }: { onSignedIn: (user: User) => void }) {
  const [mode, setMode] = useState<Mode>("login");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [sent, setSent] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const go = (next: Mode) => {
    setMode(next);
    setError(null);
    setSent(null);
    setPassword("");
    setConfirm("");
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    if (mode === "signup") {
      if (password.length < 8) return setError("Password must be at least 8 characters.");
      if (password !== confirm) return setError("The two passwords do not match.");
    }
    setBusy(true);
    try {
      if (mode === "forgot") {
        const res = await forgotPassword(email);
        setSent(res.message);
      } else {
        const user = mode === "login" ? await login(email, password) : await signup(email, password, name);
        onSignedIn(user);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const tab = (on: boolean) =>
    `flex-1 min-h-10 rounded-lg text-sm font-semibold cursor-pointer border-0 ${on ? "bg-white text-ink shadow-sm" : "bg-transparent text-muted hover:text-ink"}`;

  const canSubmit =
    mode === "forgot" ? Boolean(email) : mode === "login" ? Boolean(email && password) : Boolean(email && password && confirm);

  return (
    <AuthShell title={TITLES[mode].title} subtitle={TITLES[mode].subtitle}>
      {mode !== "forgot" ? (
        <div role="tablist" aria-label="Sign in or create account" className="flex gap-1 p-1 rounded-xl bg-[#F2F4F7]">
          <button type="button" role="tab" aria-selected={mode === "login"} onClick={() => go("login")} className={tab(mode === "login")}>
            Sign in
          </button>
          <button type="button" role="tab" aria-selected={mode === "signup"} onClick={() => go("signup")} className={tab(mode === "signup")}>
            Create account
          </button>
        </div>
      ) : null}

      {mode === "forgot" && sent ? (
        <div className="flex flex-col gap-5">
          <Alert tone="success">{sent} Check your inbox (and the spam folder). The link works only for a short time.</Alert>
          <button type="button" onClick={() => go("login")} className={primaryButton}>Back to sign in</button>
        </div>
      ) : (
        <form onSubmit={submit} className="flex flex-col gap-4" noValidate>
          {mode === "signup" ? (
            <Field label={<>Full name <span className="font-normal text-muted">(optional)</span></>} htmlFor="name">
              <input id="name" autoComplete="name" value={name} onChange={(e) => setName(e.target.value)} className={inputClass} />
            </Field>
          ) : null}

          <Field label="Email" htmlFor="email">
            <input
              id="email"
              type="email"
              autoComplete="email"
              required
              placeholder="you@company.com"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              className={inputClass}
            />
          </Field>

          {mode !== "forgot" ? (
            <Field
              label="Password"
              htmlFor="password"
              action={mode === "login" ? (
                <button type="button" onClick={() => go("forgot")} className={`${linkButton} text-[13px]`}>Forgot password?</button>
              ) : undefined}
              hint={mode === "signup" ? "At least 8 characters. Mixing letters, numbers and symbols makes it stronger." : undefined}
              hintId="pw-hint"
            >
              <PasswordInput
                id="password"
                autoComplete={mode === "login" ? "current-password" : "new-password"}
                required
                minLength={8}
                aria-describedby={mode === "signup" ? "pw-hint" : undefined}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            </Field>
          ) : null}

          {mode === "signup" ? (
            <>
              <PasswordStrength password={password} />
              <Field label="Confirm password" htmlFor="confirm">
                <PasswordInput
                  id="confirm"
                  autoComplete="new-password"
                  required
                  value={confirm}
                  onChange={(e) => setConfirm(e.target.value)}
                  aria-invalid={confirm.length > 0 && confirm !== password}
                />
              </Field>
              {confirm.length > 0 && confirm !== password ? (
                <span className="-mt-2 text-xs text-[#B42318]">The passwords do not match yet.</span>
              ) : null}
            </>
          ) : null}

          {error ? <Alert tone="error">{error}</Alert> : null}

          <button type="submit" disabled={busy || !canSubmit} className={primaryButton}>
            {busy ? "Please wait…" : mode === "login" ? "Sign in" : mode === "signup" ? "Create account" : "Send reset link"}
          </button>

          {mode === "forgot" ? (
            <p className="m-0 text-sm text-muted text-center">
              Remembered it? <button type="button" onClick={() => go("login")} className={linkButton}>Back to sign in</button>
            </p>
          ) : (
            <p className="m-0 text-sm text-muted text-center">
              {mode === "login" ? "New here? " : "Already have an account? "}
              <button type="button" onClick={() => go(mode === "login" ? "signup" : "login")} className={linkButton}>
                {mode === "login" ? "Create an account" : "Sign in"}
              </button>
            </p>
          )}
        </form>
      )}
    </AuthShell>
  );
}
