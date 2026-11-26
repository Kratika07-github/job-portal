import type { ReactNode } from "react";

/**
 * A job description as plain text. E-mail addresses become mailto links for every source, so a candidate can
 * write straight from the post. Web addresses become links only for sources whose posts are written by the
 * hiring person (HN "Who is hiring?"); other sources keep them as text.
 */
const LINKED_SOURCES = new Set(["hnhiring"]);
const PATTERN = /([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})|(https?:\/\/[^\s<>()"']+[^\s<>()"'.,;:!?])/g;

export default function Description({ text, source }: { text: string; source: string }) {
  const linkUrls = LINKED_SOURCES.has(source);
  const out: ReactNode[] = [];
  let last = 0;
  for (const m of text.matchAll(PATTERN)) {
    const at = m.index ?? 0;
    const [whole, email, url] = m;
    if (!email && !linkUrls) continue; // leave web addresses as text for this source
    if (at > last) out.push(text.slice(last, at));
    out.push(
      email ? (
        <a key={at} href={`mailto:${email}`} className="text-brand underline break-all">
          {email}
        </a>
      ) : (
        <a key={at} href={url} target="_blank" rel="noopener noreferrer nofollow" className="text-brand underline break-all">
          {url}
        </a>
      ),
    );
    last = at + whole.length;
  }
  if (last < text.length) out.push(text.slice(last));
  return <>{out}</>;
}
