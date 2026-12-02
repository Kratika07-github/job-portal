<#
  Apply-CopperInk-Layout.ps1   (run inside D:\job portal\job-portal\frontend)

  Emerald Neo -> Copper & Ink, part 2:
   1. src\index.css            : full Copper & Ink token set (no green left)
   2. src\layout\AppShell.tsx  : sidebar removed -> ink header with pill tab bar,
                                 content on a paper sheet, drawer on small screens
   3. Dashboard hero           : dark green band -> big greeting on paper
   4. Kit + pages              : pill buttons, copper badges, leftover green hexes
  Backup of every touched file goes to .theme-backup-layout-<time>\  (undo with -Restore)
#>
[CmdletBinding()]
param([switch]$Restore)

$ErrorActionPreference = 'Stop'
$root = (Get-Location).Path
$utf8 = New-Object System.Text.UTF8Encoding($false)

if (-not (Test-Path (Join-Path $root 'src\layout\AppShell.tsx')) -or -not (Test-Path (Join-Path $root 'package.json'))) {
  Write-Host "Ye script frontend folder ke andar chalao:  cd 'D:\job portal\job-portal\frontend'" -ForegroundColor Red
  exit 1
}

if ($Restore) {
  $last = Get-ChildItem -Path $root -Directory -Filter '.theme-backup-layout-*' -Force | Sort-Object Name -Descending | Select-Object -First 1
  if (-not $last) { Write-Host "Koi layout backup nahi mila." -ForegroundColor Red; exit 1 }
  $files = Get-ChildItem -Path $last.FullName -Recurse -File -Force
  foreach ($f in $files) {
    $rel = $f.FullName.Substring($last.FullName.Length).TrimStart('\','/')
    Copy-Item -LiteralPath $f.FullName -Destination (Join-Path $root $rel) -Force
  }
  Write-Host ("Restored {0} files from {1}" -f $files.Count, $last.Name) -ForegroundColor Green
  exit 0
}

$stamp  = Get-Date -Format 'yyyyMMdd-HHmmss'
$backup = Join-Path $root ".theme-backup-layout-$stamp"
$warn   = @()

function Save-Backup([string]$rel) {
  $src = Join-Path $root $rel
  if (-not (Test-Path $src)) { return }
  $dst = Join-Path $backup $rel
  New-Item -ItemType Directory -Force -Path (Split-Path $dst) | Out-Null
  if (-not (Test-Path $dst)) { Copy-Item -LiteralPath $src -Destination $dst -Force }
}
function Read-Src([string]$rel)  { [System.IO.File]::ReadAllText((Join-Path $root $rel)) }
function Write-Src([string]$rel, [string]$text) {
  Save-Backup $rel
  [System.IO.File]::WriteAllText((Join-Path $root $rel), $text, $utf8)
}
function Edit-Src([string]$rel, [string]$old, [string]$new, [string]$what) {
  $t = Read-Src $rel
  if ($t.Contains($new) -and -not $t.Contains($old)) { return }
  if (-not $t.Contains($old)) { $script:warn += "$rel : '$what' nahi mila (skip)"; return }
  Write-Src $rel ($t.Replace($old, $new))
}

Write-Host ""
Write-Host "Copper & Ink layout lag raha hai ..." -ForegroundColor DarkYellow

# ---------- 1. tokens ----------
$css = @'
@import "tailwindcss";

/* Copper & Ink design tokens. Every colour in the app comes from here. */
@theme {
  /* brand */
  --color-brand: #c4471a; /* copper: primary actions, links, active states */
  --color-brand-dark: #a83a12; /* copper hover / text on copper tint */
  --color-brand-soft: #fceee6; /* copper tint */
  --color-forest: #16130f; /* ink: header frame, dark bands, dark cards */
  --color-forest-2: #2b2621; /* raised ink: nav pill track, inputs on ink */
  --color-forest-3: #3a332c; /* borders and hover on ink */
  --color-lime: #e8875a; /* bright copper: accents on ink, fills with ink text */
  --color-on-forest: #e8e2da; /* body text on ink */
  --color-on-forest-muted: #a39a90; /* muted text on ink */

  /* neutrals (warm paper and stone) */
  --color-ink: #16130f;
  --color-body: #2b2621;
  --color-muted: #5c554d;
  --color-subtle: #6e665d;
  --color-line: #e6e0d8;
  --color-line-strong: #d9d1c6;
  --color-line-soft: #f0ece6;
  --color-canvas: #f3f1ee;
  --color-surface: #ffffff;
  --color-hover: #f6f3ef;

  /* status */
  --color-success: #1d6b42;
  --color-success-soft: #e6f4ec;
  --color-warning: #8a5a0b;
  --color-warning-soft: #fbf1dd;
  --color-danger: #a12a22;
  --color-danger-soft: #fbe7e5;
  --color-danger-line: #f3c4bf;
  --color-info: #1e5f8c;
  --color-info-soft: #e5f0f8;
  --color-orange: #a83a12;
  --color-orange-soft: #fceee6;
  --color-teal: #0f6b63;
  --color-teal-soft: #e3f1ef;

  /* charts */
  --color-chart-1: #c4471a;
  --color-chart-2: #0f6b63;
  --color-chart-3: #e8875a;
  --color-chart-4: #1e5f8c;
  --color-chart-5: #cfc7bd;

  --font-sans: "Satoshi", "Figtree", system-ui, sans-serif;
  --font-display: "Satoshi", "Figtree", system-ui, sans-serif;
  --font-mono: "JetBrains Mono", ui-monospace, monospace;

  --shadow-card: 0 1px 2px rgba(22, 19, 15, 0.04), 0 1px 3px rgba(22, 19, 15, 0.05);
  --shadow-pop: 0 12px 32px rgba(22, 19, 15, 0.16);
}

html { -webkit-text-size-adjust: 100%; background: var(--color-forest); }
body {
  margin: 0;
  background: var(--color-canvas);
  color: var(--color-ink);
  font-family: var(--font-sans);
  font-feature-settings: "tnum" 0;
  -webkit-font-smoothing: antialiased;
}
.tnum { font-variant-numeric: tabular-nums; }
:focus-visible { outline: 2px solid var(--color-brand); outline-offset: 2px; }
@media (prefers-reduced-motion: reduce) { * { animation: none !important; transition: none !important; } }
@keyframes shimmer { 0% { background-position: -400px 0; } 100% { background-position: 400px 0; } }
.skeleton {
  background: linear-gradient(90deg, var(--color-line-soft) 0px, #f7f4f0 160px, var(--color-line-soft) 320px);
  background-size: 800px 100%;
  animation: shimmer 1.4s linear infinite;
}
'@
Write-Src 'src\index.css' ($css -replace "`r?`n", "`n")
Write-Host "  [1/4] src\index.css           tokens"

# ---------- 2. app shell ----------
$app = @'
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { Link, NavLink, useLocation, useNavigate } from "react-router-dom";

import type { User } from "../api";
import NotificationBell from "../components/NotificationBell";
import { Icon, type IconName } from "../components/kit";
import { useSavedJobs } from "../lib/saved";

type NavItem = { to: string; label: string; icon: IconName; end?: boolean; badge?: string };

function initialsOf(user: User) {
  const words = (user.name || user.email.split("@")[0]).split(/[\s._-]+/).filter(Boolean);
  return ((words[0]?.[0] ?? "") + (words[1]?.[0] ?? "")).toUpperCase() || "?";
}

function useNav(user: User) {
  const saved = useSavedJobs();
  const workspace: NavItem[] = [
    { to: "/", label: "Dashboard", icon: "dashboard", end: true },
    { to: "/jobs", label: "Job Explorer", icon: "briefcase" },
    { to: "/saved", label: "Saved", icon: "bookmark", badge: saved.items.length ? String(saved.items.length) : undefined },
    { to: "/targets", label: "Companies", icon: "building" },
    { to: "/opportunities", label: "Opportunities", icon: "trend" },
    { to: "/outlook", label: "Market Intelligence", icon: "chart" },
  ];
  const admin: NavItem[] = user.is_admin
    ? [
        { to: "/sources", label: "Sources", icon: "database" },
        { to: "/admin/users", label: "Users", icon: "users" },
        { to: "/admin/intel-reports", label: "Intel reports", icon: "report" },
      ]
    : [];
  return { workspace, admin };
}

function Logo() {
  return (
    <Link to="/" className="flex items-center gap-2.5 no-underline text-white shrink-0">
      <span aria-hidden="true" className="w-8 h-8 rounded-[10px] bg-brand flex items-center justify-center">
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#FFFFFF" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round"><path d="M5 5h14L5 19h14" /></svg>
      </span>
      <span className="text-[18px] font-bold tracking-tight">Ziventra</span>
    </Link>
  );
}

/** Copper & Ink: pill tab bar in the ink header. Active tab is a white pill. */
function PillNav({ items }: { items: NavItem[] }) {
  return (
    <div className="flex items-center gap-0.5 p-1 rounded-full bg-forest-2">
      {items.map((it) => (
        <NavLink
          key={it.to}
          to={it.to}
          end={it.end}
          className={({ isActive }) =>
            `flex items-center gap-1.5 h-9 px-4 rounded-full text-[13px] font-semibold no-underline whitespace-nowrap transition-colors ${
              isActive ? "bg-white text-ink" : "text-[#CFC7BD] hover:text-white hover:bg-forest-3"
            }`
          }
        >
          {it.label}
          {it.badge ? <span className="min-w-5 px-1.5 rounded-full bg-brand text-white text-[11px] font-bold text-center tnum">{it.badge}</span> : null}
        </NavLink>
      ))}
    </div>
  );
}

function AdminMenu({ items }: { items: NavItem[] }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const { pathname } = useLocation();
  const active = items.some((it) => pathname.startsWith(it.to));
  useEffect(() => setOpen(false), [pathname]);
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", away); document.removeEventListener("keydown", esc); };
  }, [open]);
  if (!items.length) return null;
  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        aria-expanded={open}
        aria-haspopup="menu"
        onClick={() => setOpen((v) => !v)}
        className={`flex items-center gap-1 h-11 px-4 rounded-full text-[13px] font-semibold border cursor-pointer transition-colors ${
          active ? "bg-white text-ink border-white" : "bg-forest-2 text-[#CFC7BD] border-forest-3 hover:text-white"
        }`}
      >
        Admin <Icon name="chevronDown" size={15} />
      </button>
      {open ? (
        <div role="menu" className="absolute right-0 top-[calc(100%+8px)] z-50 w-56 p-1.5 rounded-2xl bg-white border border-line shadow-[var(--shadow-pop)] flex flex-col">
          {items.map((it) => (
            <NavLink
              key={it.to}
              to={it.to}
              role="menuitem"
              className={({ isActive }) =>
                `flex items-center gap-2.5 min-h-11 px-3 rounded-xl text-sm no-underline ${isActive ? "bg-brand-soft text-brand-dark font-semibold" : "text-body hover:bg-hover"}`
              }
            >
              <Icon name={it.icon} size={17} />
              {it.label}
            </NavLink>
          ))}
        </div>
      ) : null}
    </div>
  );
}

function UserMenu({ user, onSignOut }: { user: User; onSignOut: () => void }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", away); document.removeEventListener("keydown", esc); };
  }, [open]);
  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        aria-label={`Account: ${user.name || user.email}`}
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        className="w-11 h-11 rounded-full bg-canvas text-ink border-0 flex items-center justify-center text-[13px] font-bold cursor-pointer hover:bg-white"
      >
        {initialsOf(user)}
      </button>
      {open ? (
        <div className="absolute right-0 top-[calc(100%+8px)] z-50 w-72 p-2 rounded-2xl bg-white border border-line shadow-[var(--shadow-pop)] flex flex-col gap-1">
          <div className="flex items-center gap-3 p-2.5 min-w-0">
            <span aria-hidden="true" className="shrink-0 w-10 h-10 rounded-full bg-forest text-white flex items-center justify-center text-sm font-bold">{initialsOf(user)}</span>
            <span className="flex flex-col min-w-0">
              <span className="text-sm font-semibold text-ink truncate">{user.name || user.email.split("@")[0]}</span>
              <span className="text-xs text-muted truncate" title={user.email}>{user.is_admin ? "Admin" : "Member"}{" \u00B7 "}{user.email}</span>
            </span>
          </div>
          <button
            type="button"
            onClick={onSignOut}
            className="flex items-center gap-2.5 min-h-11 px-3 rounded-xl text-sm font-medium text-body bg-transparent border-0 cursor-pointer hover:bg-hover text-left"
          >
            <Icon name="logout" size={17} />
            Sign out
          </button>
        </div>
      ) : null}
    </div>
  );
}

function TopSearch({ onDone }: { onDone?: () => void }) {
  const navigate = useNavigate();
  const [q, setQ] = useState("");
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const v = q.trim();
    navigate(v ? `/jobs?q=${encodeURIComponent(v)}` : "/jobs");
    onDone?.();
  };
  return (
    <form role="search" onSubmit={submit} className="w-full">
      <label className="flex items-center gap-2.5 h-11 px-4 rounded-full bg-forest-2 border border-forest-3 focus-within:border-brand focus-within:ring-2 focus-within:ring-brand/30">
        <Icon name="search" size={17} className="text-[#CFC7BD]" />
        <span className="sr-only">Search jobs</span>
        <input
          type="search"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Search jobs, skills, companies"
          className="flex-1 min-w-0 border-0 outline-none bg-transparent text-sm text-white placeholder:text-on-forest-muted"
        />
      </label>
    </form>
  );
}

function DrawerNav({ user, onSignOut, onClose }: { user: User; onSignOut: () => void; onClose: () => void }) {
  const { workspace, admin } = useNav(user);
  const row = ({ isActive }: { isActive: boolean }) =>
    `flex items-center gap-3 min-h-11 px-3 rounded-xl text-sm no-underline ${isActive ? "bg-white text-ink font-semibold" : "text-on-forest font-medium hover:bg-forest-2 hover:text-white"}`;
  const group = (title: string, items: NavItem[]) => (
    <div className="flex flex-col gap-1">
      <span className="px-3 pb-1 text-[11px] font-bold uppercase tracking-[0.08em] text-on-forest-muted">{title}</span>
      {items.map((it) => (
        <NavLink key={it.to} to={it.to} end={it.end} onClick={onClose} className={row}>
          <Icon name={it.icon} size={18} />
          <span className="flex-1">{it.label}</span>
          {it.badge ? <span className="min-w-6 px-1.5 rounded-full bg-brand text-white text-[11px] font-bold text-center tnum">{it.badge}</span> : null}
        </NavLink>
      ))}
    </div>
  );
  return (
    <nav aria-label="Main" className="h-full flex flex-col gap-6 px-3 py-5 bg-forest overflow-y-auto">
      <div className="flex items-center justify-between px-2">
        <Logo />
        <button type="button" aria-label="Close menu" onClick={onClose} className="w-11 h-11 rounded-full bg-forest-2 border border-forest-3 text-white flex items-center justify-center cursor-pointer">
          <Icon name="close" size={18} />
        </button>
      </div>
      <div className="px-1"><TopSearch onDone={onClose} /></div>
      {group("Workspace", workspace)}
      {admin.length ? group("Admin", admin) : null}
      <div className="mt-auto flex flex-col gap-2">
        <div className="flex items-center gap-3 p-3 rounded-2xl bg-forest-2 min-w-0">
          <span aria-hidden="true" className="shrink-0 w-10 h-10 rounded-full bg-canvas text-ink flex items-center justify-center text-sm font-bold">{initialsOf(user)}</span>
          <span className="flex flex-col min-w-0">
            <span className="text-sm font-semibold text-white truncate">{user.name || user.email.split("@")[0]}</span>
            <span className="text-xs text-on-forest-muted truncate" title={user.email}>{user.is_admin ? "Admin" : "Member"}{" \u00B7 "}{user.email}</span>
          </span>
        </div>
        <button type="button" onClick={onSignOut} className="flex items-center gap-3 min-h-11 px-3 rounded-xl text-sm font-medium text-on-forest bg-transparent border-0 cursor-pointer hover:bg-forest-2 hover:text-white text-left">
          <Icon name="logout" size={18} />
          Sign out
        </button>
      </div>
    </nav>
  );
}

/** Signed-in layout (Copper & Ink): ink frame, pill tab bar on top, content on a paper sheet. Drawer below xl. */
export default function AppShell({ user, onSignOut, wide, children }: { user: User; onSignOut: () => void; wide: boolean; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const { pathname } = useLocation();
  const { workspace, admin } = useNav(user);
  useEffect(() => setOpen(false), [pathname]);
  useEffect(() => {
    if (!open) return;
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("keydown", esc);
    return () => document.removeEventListener("keydown", esc);
  }, [open]);

  return (
    <div className="min-h-screen bg-forest text-ink flex flex-col">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-[60] focus:bg-white focus:px-3 focus:py-2 focus:rounded-lg">
        Skip to content
      </a>

      <header className="sticky top-0 z-30 bg-forest">
        <div className="flex items-center gap-4 px-4 sm:px-6 h-[72px]">
          <button
            type="button"
            aria-label="Open menu"
            onClick={() => setOpen(true)}
            className="xl:hidden w-11 h-11 rounded-full bg-forest-2 border border-forest-3 flex items-center justify-center cursor-pointer text-white"
          >
            <Icon name="menu" size={20} />
          </button>
          <Logo />
          <nav aria-label="Main" className="hidden xl:flex flex-1 justify-center min-w-0">
            <PillNav items={workspace} />
          </nav>
          <div className="ml-auto xl:ml-0 flex items-center gap-2">
            <div className="hidden md:block w-[240px] 2xl:w-[300px]"><TopSearch /></div>
            <div className="hidden xl:block"><AdminMenu items={admin} /></div>
            {user.is_admin ? <NotificationBell /> : null}
            <UserMenu user={user} onSignOut={onSignOut} />
          </div>
        </div>
      </header>

      {open ? (
        <div className="xl:hidden fixed inset-0 z-50 flex" role="dialog" aria-modal="true" aria-label="Menu">
          <button type="button" aria-label="Close menu" className="absolute inset-0 bg-forest/60 border-0 cursor-pointer" onClick={() => setOpen(false)} />
          <div className="relative w-[300px] max-w-[85vw] h-full shadow-[var(--shadow-pop)]">
            <DrawerNav user={user} onSignOut={onSignOut} onClose={() => setOpen(false)} />
          </div>
        </div>
      ) : null}

      <main id="main" className="flex-1 mx-2 sm:mx-3 mb-2 sm:mb-3 rounded-[24px] bg-canvas px-4 sm:px-6 lg:px-9 pt-7 pb-12">
        <div className={`${wide ? "max-w-[1480px]" : "max-w-[1280px]"} mx-auto flex flex-col gap-6`}>{children}</div>
      </main>
    </div>
  );
}

/** Admin pages: the API already refuses non-admins (403); this keeps the screen clear for them too. */
export function RequireAdmin({ user, children }: { user: User; children: ReactNode }) {
  if (user.is_admin) return <>{children}</>;
  return (
    <div className="bg-white border border-line rounded-2xl p-8 flex flex-col items-start gap-3">
      <span className="w-11 h-11 rounded-xl bg-warning-soft text-warning flex items-center justify-center"><Icon name="shield" size={20} /></span>
      <h1 className="m-0 text-xl font-bold">Admins only</h1>
      <p className="m-0 text-sm text-muted">This page is for administrators. Ask an admin if you need access.</p>
      <Link to="/" className="text-sm font-semibold text-brand no-underline hover:underline">Back to dashboard</Link>
    </div>
  );
}
'@
Write-Src 'src\layout\AppShell.tsx' ($app -replace "`r?`n", "`n")
Write-Host "  [2/4] src\layout\AppShell.tsx top nav"

# ---------- 3. dashboard hero ----------
$hero = @'
<section className="flex flex-wrap items-end justify-between gap-5">
          <div className="flex flex-col gap-1.5">
            <span className="text-[13px] font-semibold text-subtle">{new Date().toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "long", year: "numeric" })}</span>
            <h1 className="m-0 text-[34px] sm:text-[44px] leading-[1.05] font-bold tracking-[-0.035em] text-ink">{greeting()}, {first}</h1>
            <p className="m-0 text-[15px] text-muted">Here is what is new and worth pursuing today.</p>
          </div>
          <div className="flex flex-wrap gap-2">
            <ButtonLink to="/jobs?elig=Eligible%2CLikely" variant="dark" icon="search">Find deliverable jobs</ButtonLink>
            <ButtonLink to="/opportunities" variant="secondary" icon="trend">Open pipeline</ButtonLink>
          </div>
        </section>
'@
$rel = 'src\pages\UserDashboard.tsx'
$t = Read-Src $rel
$rx = New-Object System.Text.RegularExpressions.Regex('(?s)<section className="relative overflow-hidden rounded-3xl bg-forest.*?</section>')
if ($rx.IsMatch($t)) {
  $nl = "`n"; if ($t.Contains("`r`n")) { $nl = "`r`n" }
  $h = ($hero -replace "`r?`n", $nl)
  Write-Src $rel ($rx.Replace($t, [System.Text.RegularExpressions.MatchEvaluator]{ param($m) $h }, 1))
  Write-Host "  [3/4] $rel  hero"
} else { $warn += "$rel : hero section nahi mila (skip)" }

# ---------- 4. kit, bell, labels, leftover greens ----------
$kit = 'src\components\kit\index.tsx'
Edit-Src $kit 'sm: "min-h-9 px-3 text-[13px] gap-1.5 rounded-lg", md: "min-h-11 px-4 text-sm gap-2 rounded-xl"' 'sm: "min-h-9 px-3.5 text-[13px] gap-1.5 rounded-full", md: "min-h-11 px-5 text-sm gap-2 rounded-full"' 'button sizes'
Edit-Src $kit 'lime: "bg-lime text-forest border border-lime hover:brightness-95",' 'lime: "bg-brand text-white border border-brand hover:bg-brand-dark",' 'lime button'
Edit-Src $kit 'w-8 h-8 rounded-lg flex items-center justify-center ${dark ? "bg-forest-3 text-lime" : "bg-brand-soft text-brand"}' 'w-8 h-8 rounded-full flex items-center justify-center ${dark ? "bg-brand text-white" : "bg-brand-soft text-brand"}' 'stat icon'
Edit-Src $kit 'flex flex-col gap-2.5 p-5 rounded-2xl border' 'flex flex-col gap-2.5 p-5 rounded-[20px] border' 'stat radius'

Edit-Src 'src\components\NotificationBell.tsx' 'relative w-10 h-10 shrink-0 flex items-center justify-center rounded-lg bg-transparent border-0 text-body cursor-pointer hover:bg-canvas' 'relative w-11 h-11 shrink-0 flex items-center justify-center rounded-full bg-forest-2 border border-forest-3 text-[#F3F1EE] cursor-pointer hover:bg-forest-3' 'bell button'

$labels = 'src\lib\labels.ts'
$t = Read-Src $labels
$n = $t -replace '#1d8a55','#1D6B42' -replace '#2fa38f','#0F6B63' -replace '#b5c3bb','#CFC7BD' -replace '#e07b3a','#E8875A'
if ($n -cne $t) { Write-Src $labels $n }

$hexMap = @{ 'EEF2EF'='F0ECE6'; 'F7FAF8'='F7F4F0'; 'CBE6D8'='F3CDB9'; 'E9F0EB'='F0ECE6' }
$count = 0
Get-ChildItem -Path (Join-Path $root 'src') -Recurse -File -Include *.tsx,*.ts | ForEach-Object {
  $rel = $_.FullName.Substring($root.Length).TrimStart('\','/')
  $t = Read-Src $rel
  $n = $t
  foreach ($k in $hexMap.Keys) { $n = [regex]::Replace($n, "(?i)#$k(?![0-9a-f])", '#' + $hexMap[$k]) }
  $n = $n.Replace('Emerald Neo', 'Copper & Ink')
  if ($n -cne $t) { Write-Src $rel $n; $count++ }
}
Write-Host "  [4/4] kit, bell, labels + $count files (leftover green shades)"

$gi = Join-Path $root '.gitignore'
$line = '.theme-backup-*/'
if (-not (Test-Path $gi) -or -not ((Get-Content $gi) -contains $line)) { Add-Content -Path $gi -Value $line }

Write-Host ""
if ($warn.Count) { Write-Host "Dhyan do:" -ForegroundColor Yellow; $warn | ForEach-Object { Write-Host "  $_" } ; Write-Host "" }
Write-Host "Ho gaya. Browser me http://localhost:5173 par Ctrl+Shift+R dabao." -ForegroundColor Green
Write-Host "Backup: $backup"
Write-Host "Undo  : powershell -ExecutionPolicy Bypass -File .\Apply-CopperInk-Layout.ps1 -Restore" -ForegroundColor DarkGray
