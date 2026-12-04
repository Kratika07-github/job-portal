import { Link } from "react-router-dom";

import { Badge, Banner, Button, ButtonLink, Card, EmptyState, PageHeader } from "../components/kit";
import { eligibilityTone } from "../lib/labels";
import { formatDateTime } from "../lib/format";
import { useSavedJobs } from "../lib/saved";
import CompanyMark from "../components/CompanyMark";

/** Jobs bookmarked in this browser. A snapshot of title/company is kept so the list shows even offline. */
export default function SavedJobs() {
  const saved = useSavedJobs();
  return (
    <>
      <PageHeader
        title="Saved jobs"
        subtitle={`${saved.items.length} job${saved.items.length === 1 ? "" : "s"} bookmarked`}
        actions={saved.items.length ? (
          <Button variant="danger" icon="close" onClick={() => window.confirm("Remove all saved jobs from this browser?") && saved.clear()}>
            Clear all
          </Button>
        ) : null}
      />
      <Banner tone="info">
        Saved jobs are stored <strong>only in this browser</strong>. They are not synced to your account or other devices, and clearing browser data removes them.
      </Banner>
      <Card padded={false}>
        {saved.items.length === 0 ? (
          <EmptyState icon="bookmark" title="No saved jobs yet" action={<ButtonLink to="/jobs" variant="primary" icon="briefcase">Explore jobs</ButtonLink>}>
            Use the bookmark button on any job card or job page to keep it here.
          </EmptyState>
        ) : (
          <ul className="m-0 p-0 list-none">
            {saved.items.map((j) => (
              <li key={j.id} className="flex flex-wrap items-center gap-4 px-5 py-4 border-b border-line-soft last:border-b-0">
                <CompanyMark name={j.company} />
                <Link to={`/jobs/${j.id}`} className="flex-[1_1_280px] min-w-0 no-underline text-ink">
                  <span className="block font-bold truncate hover:text-brand">{j.title ?? "(no title)"}</span>
                  <span className="block text-[13px] text-muted truncate">{j.company ?? "Company not given"}{j.location ? ` · ${j.location}` : ""}</span>
                </Link>
                {j.eligibility ? <Badge tone={eligibilityTone(j.eligibility)} dot>{j.eligibility}</Badge> : null}
                <span className="text-xs text-muted">Saved {formatDateTime(j.savedAt)}</span>
                <Button size="sm" variant="ghost" icon="close" onClick={() => saved.remove(j.id)} aria-label={`Remove ${j.title ?? "job"} from saved jobs`}>Remove</Button>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </>
  );
}
