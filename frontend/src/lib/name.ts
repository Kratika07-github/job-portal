/** Names as people expect to read them: first letter of every word in capitals ("admin" -> "Admin", "varsha bijore" -> "Varsha Bijore"). */
export function titleCase(s: string): string {
  return s.replace(/(^|[\s._-])(\p{L})/gu, (_m: string, sep: string, ch: string) => sep + ch.toUpperCase());
}

/** The name to show for a user: their name, or the part of the e-mail before @, in title case. */
export function displayName(u: { name: string | null; email: string }): string {
  return titleCase((u.name || u.email.split("@")[0]).trim());
}