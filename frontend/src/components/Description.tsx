import { useEffect, useRef, useState, type ReactNode } from "react";

/**
 * A job description as plain text, tidied and folded.
 * - Tidy: a bullet mark alone on its line ("-", "*", bullet) is joined to the text after it, and runs of blank
 *   lines become one, so posts copied from job boards do not stretch into long empty columns.
 * - Fold: long descriptions show the first part with "Show full description"; short ones show in full.
 * E-mail addresses become mailto links for every source. Web addresses become links only for sources whose
 * posts are written by the hiring person (HN "Who is hiring?"); other sources keep them as text.
 */
const LINKED_SOURCES = new Set(["hnhiring"]);
const PATTERN = /([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})|(https?:\/\/[^\s<>()"']+[^\s<>()"'.,;:!?])/g;
const BULLET = /^\s*([-*\u2022\u25AA\u25CF\u2013])\s*$/;
const FOLDED_HEIGHT = 320; // px, about 13 lines

export function tidy(text: string): string {
  const lines = text.replace(/\r\n?/g, "\n").split("\n").map((l) => l.replace(/[ \t]+$/g, ""));
  const out: string[] = [];
  for (let i = 0; i < lines.length; i++) {
    if (BULLET.test(lines[i])) {
      let j = i + 1;
      while (j < lines.length && !lines[j].trim()) j++; // skip blank lines after the lone bullet
      if (j < lines.length) {
        out.push(`\u2022 ${lines[j].trim()}`);
        i = j;
        continue;
      }
      continue; // a bullet with nothing after it: drop it
    }
    out.push(lines[i]);
  }
  return out.join("\n").replace(/\n{3,}/g, "\n\n").replace(/(\u2022 [^\n]*)\n\n(?=\u2022 )/g, "$1\n").trim();
}

function linkify(text: string, source: string): ReactNode[] {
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
  return out;
}

export default function Description({ text, source }: { text: string; source: string }) {
  const clean = tidy(text);
  const box = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  const [long, setLong] = useState(false);

  useEffect(() => {
    setOpen(false);
    const el = box.current;
    if (el) setLong(el.scrollHeight > FOLDED_HEIGHT + 40);
  }, [clean]);

  const folded = long && !open;
  return (
    <div className="flex flex-col gap-3">
      <div className="relative">
        <div ref={box} style={folded ? { maxHeight: FOLDED_HEIGHT } : undefined} className={folded ? "overflow-hidden" : ""}>
          {linkify(clean, source)}
        </div>
        {folded ? <div aria-hidden="true" className="pointer-events-none absolute inset-x-0 bottom-0 h-20 bg-gradient-to-b from-white/0 to-white" /> : null}
      </div>
      {long ? (
        <button
          type="button"
          aria-expanded={open}
          onClick={() => setOpen((v) => !v)}
          className="self-start inline-flex items-center gap-1.5 min-h-10 px-4 rounded-full border border-line-strong bg-white text-[13px] font-semibold text-ink cursor-pointer hover:border-ink whitespace-normal"
        >
          {open ? "Show less" : "Show full description"}
        </button>
      ) : null}
    </div>
  );
}