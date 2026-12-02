import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  addRequirement,
  editRequirement,
  fetchOpportunityContacts,
  fetchSkillOptions,
  type BuyerAnswer,
  type EngagementModel,
  type Requirement,
  type RequirementChannel,
  type RequirementFacts,
  type RequirementIn,
  type User,
} from "../api";
import { ANSWER_LABELS, ENGAGEMENT_LABELS, FAMILY_LABELS, REQUIREMENT_CHANNEL_LABELS } from "../lib/labels";

// A buyer-confirmed requirement: only what the buyer said. Anything not said stays empty ("not given"), never a guess.
// New ones wait for an admin's review; the same form corrects an existing one (edit mode).

const field = "min-h-10 box-border px-3 border border-[#D0D5DD] rounded-lg text-sm bg-white";
const label = "flex flex-col gap-1 text-xs text-body";
const UNITS = ["hour", "day", "week", "month", "year"] as const;
const today = () => new Date().toISOString().slice(0, 10);

type Props = {
  /** edit mode: the requirement to correct */
  initial?: Requirement;
  /** new from an opportunity: company and skill area come from it */
  triggerId?: number;
  defaultRoleFamily?: string;
  /** openings the requirement can point to (from the opportunity's evidence) */
  jobs?: { id: number; title: string | null }[];
  onDone: (r: Requirement) => void;
  onCancel?: () => void;
};

export default function RequirementForm({ initial, triggerId, defaultRoleFamily, jobs = [], onDone, onCancel }: Props) {
  const qc = useQueryClient();
  const editing = !!initial;
  const isAdmin = !!qc.getQueryData<User | null>(["me"])?.is_admin; // an admin reviews it next, not "sends" it
  const contactsFor = initial?.trigger_id ?? triggerId;
  const contacts = useQuery({
    queryKey: ["opportunity-contacts", contactsFor],
    queryFn: () => fetchOpportunityContacts(contactsFor as number),
    enabled: contactsFor != null,
    staleTime: 5 * 60_000,
  });

  const [company, setCompany] = useState("");
  const [title, setTitle] = useState(initial?.title ?? "");
  const [family, setFamily] = useState(initial?.role_family ?? defaultRoleFamily ?? "");
  const [mandatory, setMandatory] = useState<string[]>(initial?.skills_mandatory ?? []);
  const [preferred, setPreferred] = useState<string[]>(initial?.skills_preferred ?? []);
  const [other, setOther] = useState<string[]>(initial?.other_skills ?? []);
  const [positions, setPositions] = useState(initial?.positions != null ? String(initial.positions) : "");
  const [engagement, setEngagement] = useState<EngagementModel | "">(initial?.engagement_model ?? "");
  const [india, setIndia] = useState<BuyerAnswer>(initial?.india_delivery ?? "unknown");
  const [vendor, setVendor] = useState<BuyerAnswer>(initial?.vendor_accepted ?? "unknown");
  const [amount, setAmount] = useState(initial?.rate ? String(initial.rate.amount) : "");
  const [currency, setCurrency] = useState(initial?.rate?.currency ?? "USD");
  const [unit, setUnit] = useState<(typeof UNITS)[number]>(initial?.rate?.unit ?? "hour");
  const [start, setStart] = useState(initial?.start_date ?? "");
  const [months, setMonths] = useState(initial?.duration_months != null ? String(initial.duration_months) : "");
  const [deliveryNote, setDeliveryNote] = useState(initial?.delivery_note ?? "");
  const [contactId, setContactId] = useState(initial?.buyer_contact_id != null ? String(initial.buyer_contact_id) : "");
  const [buyerName, setBuyerName] = useState(initial?.buyer_name ?? "");
  const [buyerRole, setBuyerRole] = useState(initial?.buyer_role ?? "");
  const [via, setVia] = useState<RequirementChannel | "">(initial?.confirmed_via ?? "");
  const [saidOn, setSaidOn] = useState(initial?.buyer_said_on ?? today());
  const [jobIds, setJobIds] = useState<number[]>(initial?.job_ids ?? []);
  const [note, setNote] = useState(initial?.note ?? "");

  const facts = (): RequirementFacts => ({
    title: title.trim(),
    role_family: family || null,
    skills_mandatory: mandatory,
    skills_preferred: preferred.filter((s) => !mandatory.includes(s)),
    other_skills: other,
    positions: positions ? Number(positions) : null,
    engagement_model: engagement || null,
    india_delivery: india,
    vendor_accepted: vendor,
    rate: amount ? { amount: Number(amount), currency: currency.trim().toUpperCase(), unit } : null,
    start_date: start || null,
    duration_months: months ? Number(months) : null,
    delivery_note: deliveryNote.trim() || null,
    buyer_contact_id: contactId ? Number(contactId) : null,
    buyer_name: buyerName.trim() || null,
    buyer_role: buyerRole.trim() || null,
    confirmed_via: via || null,
    buyer_said_on: saidOn || null,
    job_ids: jobIds,
    note: note.trim() || null,
  });

  const save = useMutation({
    mutationFn: () => {
      if (initial) return editRequirement(initial.id, facts());
      const body: RequirementIn = { ...facts(), title: title.trim() };
      if (triggerId != null) body.trigger_id = triggerId;
      else body.company = company.trim();
      return addRequirement(body);
    },
    onSuccess: (r) => {
      qc.invalidateQueries({ queryKey: ["requirements"] });
      qc.invalidateQueries({ queryKey: ["requirement", r.id] });
      qc.invalidateQueries({ queryKey: ["requirement-summary"] });
      onDone(r);
    },
  });

  const missing =
    title.trim().length < 2
      ? "Give the role title"
      : !editing && triggerId == null && !company.trim()
        ? "Give the company"
        : !contactId && !buyerName.trim()
          ? "Who confirmed it? Choose a contact or type a name"
          : saidOn > today()
            ? "The date cannot be in the future"
            : null;
  const willBlock =
    india === "no" || vendor === "no"
      ? "The buyer said no: an admin will reject this, not confirm it."
      : india !== "yes" || vendor !== "yes"
        ? "An admin can confirm only when the buyer said yes to India delivery and to working through a vendor."
        : null;

  return (
    <form
      className="flex flex-col gap-3"
      onSubmit={(e) => {
        e.preventDefault();
        if (!missing) save.mutate();
      }}
    >
      {!editing && triggerId == null ? (
        <label className={label}>
          Company
          <input type="text" required maxLength={200} value={company} onChange={(e) => setCompany(e.target.value)} className={field} />
        </label>
      ) : null}

      <div className="flex flex-wrap gap-2">
        <label className={`${label} flex-[2_1_240px]`}>
          Role title
          <input
            type="text"
            required
            maxLength={200}
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="e.g. ServiceNow ITOM developer"
            className={field}
          />
        </label>
        <label className={`${label} flex-[1_1_160px]`}>
          Skill area
          <select value={family} onChange={(e) => setFamily(e.target.value)} className={field}>
            <option value="">—</option>
            {Object.entries(FAMILY_LABELS).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        </label>
        <label className={`${label} flex-[1_1_110px]`}>
          Positions
          <input
            type="number"
            min={1}
            max={500}
            value={positions}
            onChange={(e) => setPositions(e.target.value)}
            placeholder="not given"
            className={field}
          />
        </label>
      </div>

      <SkillPicker legend="Must-have skills" value={mandatory} onChange={setMandatory} other={other} onOther={setOther} />
      <SkillPicker legend="Nice-to-have skills" value={preferred} onChange={setPreferred} other={other} onOther={setOther} />

      <fieldset className="m-0 p-3 border border-line rounded-lg flex flex-col gap-2">
        <legend className="px-1 text-xs font-semibold text-body">What the buyer accepted</legend>
        <div className="flex flex-wrap gap-2">
          <label className={`${label} flex-[1_1_160px]`}>
            Delivery from India?
            <select value={india} onChange={(e) => setIndia(e.target.value as BuyerAnswer)} className={field}>
              {(Object.keys(ANSWER_LABELS) as BuyerAnswer[]).map((a) => (
                <option key={a} value={a}>
                  {ANSWER_LABELS[a]}
                </option>
              ))}
            </select>
          </label>
          <label className={`${label} flex-[1_1_160px]`}>
            Through a vendor (Ziventra)?
            <select value={vendor} onChange={(e) => setVendor(e.target.value as BuyerAnswer)} className={field}>
              {(Object.keys(ANSWER_LABELS) as BuyerAnswer[]).map((a) => (
                <option key={a} value={a}>
                  {ANSWER_LABELS[a]}
                </option>
              ))}
            </select>
          </label>
          <label className={`${label} flex-[1_1_180px]`}>
            Engagement model
            <select value={engagement} onChange={(e) => setEngagement(e.target.value as EngagementModel | "")} className={field}>
              <option value="">Not said</option>
              {(Object.keys(ENGAGEMENT_LABELS) as EngagementModel[]).map((m) => (
                <option key={m} value={m}>
                  {ENGAGEMENT_LABELS[m]}
                </option>
              ))}
            </select>
          </label>
        </div>
        {willBlock ? <p className="m-0 text-xs text-[#7A4B00]">{willBlock}</p> : null}
      </fieldset>

      <div className="flex flex-wrap gap-2">
        <label className={`${label} flex-[1_1_100px]`}>
          Rate
          <input type="number" min={0} step="any" value={amount} onChange={(e) => setAmount(e.target.value)} placeholder="not given" className={field} />
        </label>
        <label className={`${label} flex-[0_1_80px]`}>
          Currency
          <input type="text" maxLength={3} value={currency} onChange={(e) => setCurrency(e.target.value)} className={field} />
        </label>
        <label className={`${label} flex-[0_1_100px]`}>
          Per
          <select value={unit} onChange={(e) => setUnit(e.target.value as (typeof UNITS)[number])} className={field}>
            {UNITS.map((u) => (
              <option key={u} value={u}>
                {u}
              </option>
            ))}
          </select>
        </label>
        <label className={`${label} flex-[1_1_140px]`}>
          Start date
          <input type="date" value={start} onChange={(e) => setStart(e.target.value)} className={field} />
        </label>
        <label className={`${label} flex-[1_1_110px]`}>
          Duration (months)
          <input type="number" min={1} max={60} value={months} onChange={(e) => setMonths(e.target.value)} placeholder="not given" className={field} />
        </label>
      </div>

      <label className={label}>
        Delivery conditions (optional)
        <input
          type="text"
          maxLength={500}
          value={deliveryNote}
          onChange={(e) => setDeliveryNote(e.target.value)}
          placeholder="e.g. 4 hours overlap with EST, client laptop, background check"
          className={field}
        />
      </label>

      <fieldset className="m-0 p-3 border border-line rounded-lg flex flex-col gap-2">
        <legend className="px-1 text-xs font-semibold text-body">Who confirmed it</legend>
        {contactsFor != null ? (
          <label className={label}>
            Contact person
            <select value={contactId} onChange={(e) => setContactId(e.target.value)} className={field}>
              <option value="">{contacts.isLoading ? "Loading contacts…" : contacts.data?.length ? "— (or type a name below)" : "No contacts for this company"}</option>
              {(contacts.data ?? []).map((c) => (
                <option key={c.id} value={c.id}>
                  {[c.name, c.title, c.role].filter(Boolean).join(" · ") || `Contact ${c.id}`}
                </option>
              ))}
            </select>
          </label>
        ) : null}
        <div className="flex flex-wrap gap-2">
          <label className={`${label} flex-[1_1_160px]`}>
            Name
            <input type="text" maxLength={200} value={buyerName} onChange={(e) => setBuyerName(e.target.value)} className={field} />
          </label>
          <label className={`${label} flex-[1_1_160px]`}>
            Their role
            <input
              type="text"
              maxLength={200}
              value={buyerRole}
              onChange={(e) => setBuyerRole(e.target.value)}
              placeholder="e.g. delivery manager"
              className={field}
            />
          </label>
          <label className={`${label} flex-[1_1_120px]`}>
            How
            <select value={via} onChange={(e) => setVia(e.target.value as RequirementChannel | "")} className={field}>
              <option value="">—</option>
              {(Object.keys(REQUIREMENT_CHANNEL_LABELS) as RequirementChannel[]).map((c) => (
                <option key={c} value={c}>
                  {REQUIREMENT_CHANNEL_LABELS[c]}
                </option>
              ))}
            </select>
          </label>
          <label className={`${label} flex-[1_1_140px]`}>
            When
            <input type="date" value={saidOn} max={today()} onChange={(e) => setSaidOn(e.target.value)} className={field} />
          </label>
        </div>
      </fieldset>

      {jobs.length > 0 ? (
        <fieldset className="m-0 p-0 border-0 flex flex-col gap-1 text-xs text-body">
          <legend className="mb-1">Openings it is about (optional)</legend>
          <div className="max-h-[120px] overflow-auto flex flex-col gap-1">
            {jobs.map((j) => (
              <label key={j.id} className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={jobIds.includes(j.id)}
                  onChange={(e) => setJobIds(e.target.checked ? [...jobIds, j.id] : jobIds.filter((x) => x !== j.id))}
                />
                {j.title ?? `Job ${j.id}`}
              </label>
            ))}
          </div>
        </fieldset>
      ) : null}

      <label className={label}>
        Note (optional)
        <input type="text" maxLength={2000} value={note} onChange={(e) => setNote(e.target.value)} className={field} />
        <span className="font-semibold text-[#9A3412]">No personal data about candidates (no names, CVs or contact details).</span>
      </label>

      <div className="flex flex-wrap items-center gap-2">
        <button
          type="submit"
          disabled={save.isPending || !!missing}
          className="min-h-10 px-3.5 rounded-lg text-sm font-semibold bg-brand text-white border border-brand disabled:opacity-50"
        >
          {editing ? "Save changes" : isAdmin ? "Save requirement" : "Send for admin review"}
        </button>
        {onCancel ? (
          <button type="button" onClick={onCancel} className="min-h-10 px-3.5 rounded-lg text-sm font-semibold bg-white border border-[#D0D5DD]">
            Cancel
          </button>
        ) : null}
        {missing ? <span className="text-xs text-muted">{missing}</span> : null}
      </div>
      {save.isError ? (
        <p role="alert" className="m-0 text-xs text-[#B42318]">
          {save.error instanceof Error ? save.error.message : String(save.error)}
        </p>
      ) : null}
    </form>
  );
}

/** Skills from the ontology (by name); a name that is not in it goes to "other skills". */
function SkillPicker({
  legend,
  value,
  onChange,
  other,
  onOther,
}: {
  legend: string;
  value: string[];
  onChange: (ids: string[]) => void;
  other: string[];
  onOther: (names: string[]) => void;
}) {
  const options = useQuery({ queryKey: ["skill-options"], queryFn: fetchSkillOptions, staleTime: Infinity });
  const [text, setText] = useState("");
  // a typed name finds the skill by its label first, then by a synonym (as JDs write it, e.g. "Discovery")
  const byName = useMemo(() => {
    const m = new Map<string, string>();
    for (const o of options.data ?? []) for (const syn of o.synonyms) if (!m.has(syn.toLowerCase())) m.set(syn.toLowerCase(), o.id);
    for (const o of options.data ?? []) m.set(o.label.toLowerCase(), o.id);
    return m;
  }, [options.data]);
  const labelOf = useMemo(() => new Map((options.data ?? []).map((o) => [o.id, o.label])), [options.data]);
  const listId = `skills-${legend.replace(/\W+/g, "-").toLowerCase()}`;

  const add = () => {
    const name = text.trim();
    if (!name) return;
    const id = byName.get(name.toLowerCase());
    if (id) {
      if (!value.includes(id)) onChange([...value, id]);
    } else if (!other.some((o) => o.toLowerCase() === name.toLowerCase())) {
      onOther([...other, name]);
    }
    setText("");
  };

  return (
    <fieldset className="m-0 p-0 border-0 flex flex-col gap-1 text-xs text-body">
      <legend className="mb-1">{legend}</legend>
      <div className="flex gap-2">
        <input
          type="text"
          list={listId}
          value={text}
          maxLength={60}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              add();
            }
          }}
          placeholder="Type a skill, e.g. Discovery"
          className={`${field} flex-1 min-w-0`}
        />
        <datalist id={listId}>
          {(options.data ?? []).map((o) => (
            <option key={o.id} value={o.label}>
              {o.spec ? `${o.platform} · ${o.spec}` : o.platform}
            </option>
          ))}
        </datalist>
        <button type="button" onClick={add} className="min-h-10 px-3 rounded-lg text-sm font-semibold bg-white border border-[#D0D5DD]">
          Add
        </button>
      </div>
      {value.length > 0 ? (
        <ul className="m-0 p-0 list-none flex flex-wrap gap-1.5">
          {value.map((id) => (
            <li key={id} className="flex items-center gap-1 px-2.5 py-1 rounded-full bg-brand-soft text-brand-dark font-semibold">
              {labelOf.get(id) ?? id}
              <button
                type="button"
                aria-label={`Remove ${labelOf.get(id) ?? id}`}
                onClick={() => onChange(value.filter((x) => x !== id))}
                className="bg-transparent border-0 p-0 cursor-pointer text-brand-dark"
              >
                ×
              </button>
            </li>
          ))}
        </ul>
      ) : null}
      {legend.startsWith("Must") && other.length > 0 ? (
        <p className="m-0 flex flex-wrap items-center gap-1.5">
          <span className="text-muted">Other skills (not in our list):</span>
          {other.map((o) => (
            <span key={o} className="flex items-center gap-1 px-2.5 py-1 rounded-full bg-[#F2F4F7] font-semibold">
              {o}
              <button
                type="button"
                aria-label={`Remove ${o}`}
                onClick={() => onOther(other.filter((x) => x !== o))}
                className="bg-transparent border-0 p-0 cursor-pointer"
              >
                ×
              </button>
            </span>
          ))}
        </p>
      ) : null}
    </fieldset>
  );
}
