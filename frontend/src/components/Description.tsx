import type { ReactNode } from "react";

/**
 * A job description as plain text. For sources whose posts are written by the hiring person
 * (HN "Who is hiring?"), e-mail addresses become mailto links and web addresses become links,
 * so a candidate can apply straight from the post. Other sources are shown as before.
 */
const LINKED_SOURCES = new Set(["hnhiring"]);
const PATTERN = /([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})|(https?:\/\/[^\s<>()"']+[^\s<>()"'.,;:!?])/g;

export default function Description({ text, source }: { text: string; source: string }) {
  if (!LINKED_SOURCES.has(source)) return <>{text}</>;
  const out: ReactNode[] = [];
  let last = 0;
  for (const m of text.matchAll(PATTERN)) {
    const at = m.index ?? 0;
    if (at > last) out.push(text.slice(last, at));
    const [whole, email, url] = m;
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
