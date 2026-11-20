#!/bin/bash
# Radancy (TalentBrew) careers sites: how does the job search answer? Output: ~/Downloads/radancy_check.txt
UA="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"
o=~/Downloads/radancy_check.txt; : > "$o"
Q='ActiveFacetID=0&CurrentPage=1&RecordsPerPage=15&Distance=50&RadiusUnitType=0&Keywords=&Location=&ShowRadius=False&IsPagination=False&CustomFacetName=&FacetTerm=&FacetType=0&SearchResultsModuleName=Search+Results&SearchFiltersModuleName=Search+Filters&SortDirection=1&SearchType=5&PostalCode=&fc=&fl=&fcf=&afc=&afl=&afcf='
for h in jobs.citi.com careers.unitedhealthgroup.com jobsusa.innovasolutions.com jobsusa.hiregenics.com; do
  echo "===== $h" >> "$o"
  for sort in 0 1 2; do
    curl -s -m 40 -A "$UA" -H "X-Requested-With: XMLHttpRequest" -H "Accept: application/json, text/javascript, */*; q=0.01" \
      "https://$h/search-jobs/results?$Q&SortCriteria=$sort" -o /tmp/radancy.json -w "sort=$sort HTTP %{http_code} %{content_type} bytes=%{size_download}\n" >> "$o"
    python3 - >> "$o" <<'EOF'
import json, re
raw = open("/tmp/radancy.json", encoding="utf-8", errors="replace").read()
try:
    d = json.loads(raw)
except ValueError:
    print("  not JSON:", re.sub(r"\s+", " ", raw[:200])); raise SystemExit
print("  keys:", list(d)[:10], "hasJobs:", d.get("hasJobs"))
html = d.get("results") or ""
t = re.sub(r"\s+", " ", html)
print("  total:", re.findall(r'data-total-results="(\d+)"|data-total-job-results="(\d+)"|(\d[\d,]*) (?:results|jobs)', t)[:3])
jobs = re.findall(r'<a[^>]*href="(/job/[^"]+)"[^>]*>(.*?)</a>', t)
print("  job links:", len(jobs))
for href, inner in jobs[:4]:
    print("   -", href, "|", re.sub(r"<[^>]+>", " | ", inner)[:220])
i = t.find('href="/job/')
print("  first job html:", t[max(0, i - 200):i + 900] if i >= 0 else "-")
EOF
  done
done
echo done
