#!/bin/bash
# Radancy check 2: smaller pages (no filters, more jobs per page) + where the job page shows its date.
# Output: ~/Downloads/radancy_check2.txt
UA="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"
o=~/Downloads/radancy_check2.txt; : > "$o"
for h in jobs.citi.com careers.unitedhealthgroup.com; do
  echo "===== $h" >> "$o"
  for v in "100|Search+Filters" "100|" "50|" ; do
    n=${v%%|*}; f=${v#*|}
    Q="ActiveFacetID=0&CurrentPage=2&RecordsPerPage=$n&Distance=50&RadiusUnitType=0&Keywords=&Location=&ShowRadius=False&IsPagination=True&CustomFacetName=&FacetTerm=&FacetType=0&SearchResultsModuleName=Search+Results&SearchFiltersModuleName=$f&SortCriteria=0&SortDirection=0&SearchType=5&PostalCode=&fc=&fl=&fcf=&afc=&afl=&afcf="
    curl -s -m 60 -A "$UA" -H "X-Requested-With: XMLHttpRequest" -H "Accept: application/json, text/javascript, */*; q=0.01" \
      "https://$h/search-jobs/results?$Q" -o /tmp/radancy.json -w "per_page=$n filters=[$f] page=2 HTTP %{http_code} bytes=%{size_download} time=%{time_total}s\n" >> "$o"
    python3 - >> "$o" <<'EOF'
import json, re
try:
    d = json.load(open("/tmp/radancy.json", encoding="utf-8", errors="replace"))
except ValueError:
    print("  not JSON"); raise SystemExit
t = re.sub(r"\s+", " ", d.get("results") or "")
ids = re.findall(r'data-job-id="(\d+)"', t)
print("  jobs on page:", len(set(ids)), " first ids:", list(dict.fromkeys(ids))[:3], " filters bytes:", len(d.get("filters") or ""))
EOF
  done
  # one job page: where is the date?
  path=$(python3 -c "import json,re; t=json.load(open('/tmp/radancy.json')).get('results') or ''; m=re.search(r'href=\"(/job/[^\"]+)\"', t); print(m.group(1) if m else '')")
  echo "--- job page https://$h$path" >> "$o"
  curl -s -m 40 -A "$UA" "https://$h$path" | python3 -c "
import sys, re
t = re.sub(r'\s+', ' ', sys.stdin.read())
print('  bytes', len(t))
for p in [r'\"datePosted\"\s*:\s*\"[^\"]+\"', r'itemprop=\"datePosted\"[^>]{0,80}', r'job-date[^<]{0,80}<?[^<]{0,40}', r'[Pp]osted[^<]{0,60}', r'\"@type\"\s*:\s*\"JobPosting\"', r'ats-description|job-description']:
    print('  ', p[:28], '->', re.findall(p, t)[:2])
" >> "$o"
done
echo done
