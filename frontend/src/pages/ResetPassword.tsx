import { useState, type FormEvent } from "react";

import { resetPassword } from "../api";
import { Alert, AuthShell, Field, PasswordInput, PasswordStrength, primaryButton } from "../components/auth";

/** Opened from the "forgot password" email: /reset-password?token=... */
export default function ResetPasswordPage({ onDone }: { onDone: () => void }) {
  const token = new URLSearchParams(window.location.search).get("token") ?? "";
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    if (password.length < 8) return setError("Password must be at least 8 characters.");
    if (password !== confirm) return setError("The two passwords do not match.");
    setBusy(true);
    try {
      const res = await resetPassword(token, password);
      setDone(res.message);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  if (!token) {
    return (
      <AuthShell title="Link not complete" subtitle="This page needs the full link from the reset email.">
        <Alert tone="error">Open the link from the email again, or ask for a new one from the sign-in page.</Alert>
        <button type="button" onClick={onDone} className={primaryButton}>Go to sign in</button>
      </AuthShell>
    );
  }

  if (done) {
    return (
      <AuthShell title="Password changed" subtitle="You were signed out on every device for safety.">
        <Alert tone="success">{done}</Alert>
        <button type="button" onClick={onDone} className={primaryButton}>Sign in</button>
      </AuthShell>
    );
  }

  return (
    <AuthShell title="Choose a new password" subtitle="Pick something you have not used here before.">
      <form onSubmit={submit} className="flex flex-col gap-4" noValidate>
        <Field label="New password" htmlFor="new-password" hint="At least 8 characters." hintId="new-pw-hint">
          <PasswordInput
            id="new-password"
            autoComplete="new-password"
            required
            minLength={8}
            aria-describedby="new-pw-hint"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </Field>
        <PasswordStrength password={password} />
        <Field label="Confirm new password" htmlFor="confirm-password">
          <PasswordInput
            id="confirm-password"
            autoComplete="new-password"
            required
            value={confirm}
            onChange={(e) => setConfirm(e.target.value)}
            aria-invalid={confirm.length > 0 && confirm !== password}
          />
        </Field>
        {error ? <Alert tone="error">{error}</Alert> : null}
        <button type="submit" disabled={busy || !password || !confirm} className={primaryButton}>
          {busy ? "Please wait…" : "Save new password"}
        </button>
        <button type="button" onClick={onDone} className="p-0 bg-transparent border-0 text-sm font-semibold text-brand cursor-pointer hover:underline self-center">
          Back to sign in
        </button>
      </form>
    </AuthShell>
  );
}
