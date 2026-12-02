<#
  Switch-Theme-CopperInk.ps1
  Ziventra UI: "11 · Emerald Neo" theme  ->  "12 · Copper & Ink" theme

  Kya karta hai:
   - Project ke saare UI files (css/scss/html/js/jsx/ts/tsx/vue/svelte/json/...) me
     Emerald Neo ke hex/rgba colors ko Copper & Ink ke colors se badal deta hai.
   - Status colors (Eligible / Likely / Review / Restricted ...) sahi rakhta hai:
     Eligible hara hi rahega, sirf brand emerald copper banega.
   - Har badle hue file ka backup .theme-backup-<time>\ folder me rakhta hai.
   - End me report: kitni files badli, kya bacha (Tailwind "emerald-*" classes etc.)

  Chalane ka tarika (PowerShell, project folder ke andar):
    .\Switch-Theme-CopperInk.ps1 -DryRun      # sirf preview, kuch nahi badlega
    .\Switch-Theme-CopperInk.ps1              # asli change + backup
    .\Switch-Theme-CopperInk.ps1 -Restore     # last backup se wapas Emerald Neo
#>

[CmdletBinding()]
param(
  [string]$Path = (Get-Location).Path,
  [switch]$DryRun,
  [switch]$NoBackup,
  [switch]$Restore
)

$ErrorActionPreference = 'Stop'
$root = (Resolve-Path $Path).Path
$utf8 = New-Object System.Text.UTF8Encoding($false)

# ---------------- Restore mode ----------------
if ($Restore) {
  $last = Get-ChildItem -Path $root -Directory -Filter '.theme-backup-*' -Force |
          Sort-Object Name -Descending | Select-Object -First 1
  if (-not $last) { Write-Host "Koi backup nahi mila ($root\.theme-backup-*)" -ForegroundColor Red; exit 1 }
  $files = Get-ChildItem -Path $last.FullName -Recurse -File -Force
  foreach ($f in $files) {
    $rel = $f.FullName.Substring($last.FullName.Length).TrimStart('\','/')
    $dest = Join-Path $root $rel
    Copy-Item -LiteralPath $f.FullName -Destination $dest -Force
  }
  Write-Host ("Restored {0} files from {1}" -f $files.Count, $last.Name) -ForegroundColor Green
  exit 0
}

# ---------------- Color maps ----------------
# Emerald Neo  ->  Copper & Ink   (exact hex values from the design canvas)
$Map = [ordered]@{
  # Ink / text
  '0B2A22' = '16130F'   # primary text, sidebar bg      -> ink
  '1C3A30' = '2B2621'   # strong body text              -> ink 800
  '4C5F56' = '5C554D'   # muted text                    -> warm grey
  '5A6C63' = '5C554D'   # unconfirmed text
  '8A9A92' = 'A39A90'
  '9DB0A6' = 'A39A90'

  # Light surfaces / borders
  'F4F7F5' = 'F3F1EE'   # app background                -> paper
  'EDF2EF' = 'F0ECE6'   # row hairlines, tracks
  'EDF1EF' = 'F1EEEA'   # neutral chip bg
  'E8EFEB' = 'F0ECE6'
  'E5ECE8' = 'E8E2DA'
  'E3EBE6' = 'E6E0D8'
  'DFE8E2' = 'E6E0D8'   # card border
  'CFDDD6' = 'D9D1C6'
  'C9D6CF' = 'CFC7BD'   # neutral chart bars / dividers
  'B5C4BC' = 'BFB6AB'

  # Dark chrome (sidebar / hero band)
  '0F3529' = '16130F'   # hero band                     -> ink
  '173F33' = '2B2621'
  '16443A' = '2B2621'   # inputs on dark
  '1D5240' = '3A332C'   # active nav item
  '1D4A3B' = '3A332C'   # borders on dark
  '2B5A49' = '3A332C'
  '3C6E5C' = '4A423A'   # ghost button border on dark
  '2E6E57' = '4A423A'
  'C3D7CD' = 'E8E2DA'   # nav text on dark
  'DDEBE4' = 'E8E2DA'
  'A9C4B8' = 'A39A90'   # muted text on dark
  '8FB3A3' = 'A39A90'

  # Brand accent
  '0E7A55' = 'C4471A'   # emerald primary               -> copper
  '2E8F6A' = 'C4471A'
  'B8F36B' = 'C4471A'   # lime highlight                -> copper
  'E3F3EC' = 'FCEEE6'   # brand tint chip bg            -> copper tint
  'D6EDE2' = 'F3CDB9'
  'CFE3D9' = 'F3CDB9'
  'C6E3D5' = 'F3CDB9'
  'C4E6D6' = 'F3CDB9'
  'BFE3D2' = 'F3CDB9'
  'C4E6DF' = 'F3CDB9'
  'A7D9C1' = 'F3CDB9'   # light chart series
  '7CC4A4' = 'F6B99C'
  '3E7A2E' = '1D6B42'

  # Status colours (Copper & Ink versions)
  'E0F1EE' = 'E3F1EF'   # Likely bg
  '1E6E5F' = '0F6B63'   # Likely text
  '3BAA94' = '0F6B63'   # Likely dot / bar
  'FBF1DC' = 'FBF1DD'   # Review bg
  'FCEDE4' = 'FCEEE6'   # Location limited bg
  'A8481B' = 'A83A12'   # Location limited text
  'E58A55' = 'A83A12'   # Location limited dot
  'FBE8E6' = 'FBE7E5'   # Restricted bg
}

# Lines that talk about status: emerald there means "Eligible", so it stays GREEN.
$StatusMap = @{
  '0E7A55' = '1D6B42'
  'E3F3EC' = 'E6F4EC'
}
$StatusLine = '(?i)eligib|success|positive|\bok\b|approved|verified'

# rgba() versions
$RgbaMap = @{
  '184,243,107' = '196,71,26'   # lime   -> copper
  '14,122,85'   = '196,71,26'   # emerald-> copper
  '11,42,34'    = '22,19,15'    # ink
  '15,53,41'    = '22,19,15'
}

# ---------------- Files ----------------
$exts = @('.css','.scss','.sass','.less','.html','.htm','.js','.jsx','.ts','.tsx',
          '.mjs','.cjs','.vue','.svelte','.astro','.json','.svg','.xml','.ejs','.hbs','.php','.cshtml','.razor')
$skip = '\\(node_modules|\.git|\.next|\.nuxt|\.svelte-kit|dist|build|out|coverage|\.turbo|\.cache|\.vercel|\.theme-backup-[^\\]+)\\'

$files = Get-ChildItem -Path $root -Recurse -File -Force -ErrorAction SilentlyContinue | Where-Object {
  ($exts -contains $_.Extension.ToLower()) -and
  ($_.FullName -notmatch $skip) -and
  ($_.Name -notmatch '\.min\.(js|css)$') -and
  ($_.Name -ne 'package-lock.json') -and ($_.Name -ne 'Switch-Theme-CopperInk.ps1') -and
  ($_.Length -lt 3MB)
}

# keeps the original letter case of the hex (#0e7a55 -> #c4471a)
function Convert-Case([string]$orig, [string]$new) {
  if ($orig -ceq $orig.ToLower()) { return $new.ToLower() } else { return $new.ToUpper() }
}

$hexKeys = ($Map.Keys | ForEach-Object { $_ }) -join '|'
$hexRx   = New-Object System.Text.RegularExpressions.Regex("#($hexKeys)(?![0-9A-Fa-f])", 'IgnoreCase')
$rgbaRx  = New-Object System.Text.RegularExpressions.Regex('rgba?\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})', 'IgnoreCase')

function Convert-Line([string]$line) {
  $isStatus = $line -match $StatusLine

  # 1) Pair fixes (text colour on accent backgrounds must stay readable)
  #    lime bg + ink text   -> copper bg + white text
  $line = [regex]::Replace($line, '(?i)(#B8F36B\s*;?\s*color\s*:\s*)#0B2A22', '${1}#FFFFFF')
  $line = [regex]::Replace($line, '(?i)(bg-\[#B8F36B\][^"''`]*?text-\[)#0B2A22(\])', '${1}#FFFFFF${2}')
  $line = [regex]::Replace($line, '(?i)(text-\[)#0B2A22(\][^"''`]*?bg-\[#B8F36B\])', '${1}#FFFFFF${2}')
  #    lime used as TEXT (on dark) -> light copper so it stays readable
  $line = [regex]::Replace($line, '(?i)((?<![-\w])color\s*:\s*|text-\[|fill\s*=\s*["''])#B8F36B', '${1}#F6B99C')
  $line = [regex]::Replace($line, '(?i)(#0B2A22["'']\s*,\s*["''])#B8F36B', '${1}#F6B99C')   # [ink bg, lime text] pairs in JS arrays
  #    emerald text on emerald tint chip -> deep copper on copper tint (brand only)
  if (-not $isStatus) {
    $line = [regex]::Replace($line, '(?i)(#E3F3EC\s*;?\s*color\s*:\s*)#0E7A55', '${1}#A83A12')
  }

  # 2) Hex swap
  $line = $hexRx.Replace($line, {
    param($m)
    $k = $m.Groups[1].Value.ToUpper()
    if ($isStatus -and $StatusMap.ContainsKey($k)) { $v = $StatusMap[$k] } else { $v = $Map[$k] }
    '#' + (Convert-Case $m.Groups[1].Value $v)
  })

  # 3) rgba swap
  $line = $rgbaRx.Replace($line, {
    param($m)
    $key = '{0},{1},{2}' -f $m.Groups[1].Value, $m.Groups[2].Value, $m.Groups[3].Value
    if ($RgbaMap.ContainsKey($key)) {
      $p = $RgbaMap[$key].Split(',')
      $m.Value.Substring(0, $m.Value.IndexOf('(') + 1) + ('{0}, {1}, {2}' -f $p[0], $p[1], $p[2])
    } else { $m.Value }
  })
  return $line
}

$stamp     = Get-Date -Format 'yyyyMMdd-HHmmss'
$backupDir = Join-Path $root ".theme-backup-$stamp"
$changed   = 0
$statusHits = 0
$report    = @()

Write-Host ""
Write-Host "Emerald Neo  ->  Copper & Ink" -ForegroundColor DarkYellow
Write-Host "Folder : $root"
Write-Host ("Files  : {0} scanned{1}" -f $files.Count, $(if ($DryRun) { '  (DRY RUN - kuch save nahi hoga)' } else { '' }))
Write-Host ""

foreach ($f in $files) {
  $text = [System.IO.File]::ReadAllText($f.FullName)
  if ($text -notmatch '(?i)#(' + $hexKeys + ')(?![0-9a-f])|rgba?\(\s*(184\s*,\s*243|14\s*,\s*122|11\s*,\s*42|15\s*,\s*53)') { continue }

  # split keeping line endings
  $parts = [regex]::Split($text, '(\r?\n)')
  $sb = New-Object System.Text.StringBuilder
  foreach ($p in $parts) {
    if ($p -eq "`n" -or $p -eq "`r`n") { [void]$sb.Append($p); continue }
    if ($p -match $StatusLine -and $p -match '(?i)#(0E7A55|E3F3EC)') { $statusHits++ }
    [void]$sb.Append((Convert-Line $p))
  }
  $new = $sb.ToString()
  if ($new -ceq $text) { continue }

  $changed++
  $rel = $f.FullName.Substring($root.Length).TrimStart('\','/')
  $n = ([regex]::Matches($text, '(?i)#(' + $hexKeys + ')(?![0-9a-f])')).Count
  $report += [pscustomobject]@{ File = $rel; Colors = $n }

  if (-not $DryRun) {
    if (-not $NoBackup) {
      $bk = Join-Path $backupDir $rel
      New-Item -ItemType Directory -Force -Path (Split-Path $bk) | Out-Null
      Copy-Item -LiteralPath $f.FullName -Destination $bk -Force
    }
    [System.IO.File]::WriteAllText($f.FullName, $new, $utf8)
  }
}

if ($report.Count) { $report | Sort-Object Colors -Descending | Format-Table -AutoSize | Out-String | Write-Host }

Write-Host ("{0} files {1}" -f $changed, $(if ($DryRun) { 'badlengi (preview)' } else { 'badal di gayi' })) -ForegroundColor Green
if ($statusHits) { Write-Host ("{0} status lines me Eligible ko hara (#1D6B42) rakha gaya" -f $statusHits) -ForegroundColor DarkGray }
if (-not $DryRun -and -not $NoBackup -and $changed) { Write-Host "Backup : $backupDir" -ForegroundColor DarkGray }

# ---------------- Leftovers to check by hand ----------------
$left = $files | Select-String -Pattern '\b(emerald|lime|green|teal)-(50|[1-9]00|950)\b|--(emerald|lime)[\w-]*|Emerald Neo' -AllMatches -ErrorAction SilentlyContinue |
        Select-Object -First 25
if ($left) {
  Write-Host ""
  Write-Host "Dhyan do: ye named colours hex nahi hain, inhe haath se dekho (ya Tailwind config me map karo):" -ForegroundColor Yellow
  $left | ForEach-Object { Write-Host ("  {0}:{1}  {2}" -f $_.Path.Substring($root.Length).TrimStart('\','/'), $_.LineNumber, $_.Line.Trim().Substring(0, [Math]::Min(110, $_.Line.Trim().Length))) }
}
Write-Host ""
if ($DryRun) { Write-Host "Sab theek lage to bina -DryRun ke dobara chalao." -ForegroundColor Cyan }
else { Write-Host "Ab dev server chalao (npm run dev) aur browser refresh karo. Undo: .\Switch-Theme-CopperInk.ps1 -Restore" -ForegroundColor Cyan }
