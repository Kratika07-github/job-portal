import { CompanyLogo } from "./kit";
import { hostOf, useCompanyDomains } from "../lib/logos";

/** A company's logo (from its own website on the target list) or its initials tile. */
export default function CompanyMark({ name, targetId, website, size = 40 }: {
  name: string | null | undefined; targetId?: number | null; website?: string | null; size?: number;
}) {
  const domains = useCompanyDomains();
  const domain = hostOf(website) ?? domains.byId(targetId) ?? domains.byName(name);
  return <CompanyLogo name={name} domain={domain} size={size} />;
}
