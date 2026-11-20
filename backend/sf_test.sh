#!/bin/bash
# Run from the backend folder (needs $DB). Checks how each SuccessFactors careers site answers.
UA="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"
psql "$DB" -At -F'|' -c "SELECT name, career_page FROM target_companies WHERE career_ats='successfactors' AND career_page IS NOT NULL ORDER BY name;" |
while IFS='|' read -r name page; do
  host=$(echo "$page" | sed -E 's#^(https?://[^/]+).*#\1#')
  path=$(echo "$page" | sed -E 's#^https?://[^/]+##')
  echo "===== $name  ($page)"
  for base in "$host" "$host$(echo "$path" | sed -E 's#^(/[^/?]+).*#\1#')"; do
    url="$base/search/?q=&sortColumn=referencedate&sortDirection=desc&startrow=0"
    out=$(curl -s -m 25 -A "$UA" -w "\n__HTTP %{http_code} %{url_effective}" "$url")
    code=$(echo "$out" | tail -1)
    rows=$(echo "$out" | grep -o 'class="data-row' | wc -l | tr -d ' ')
    label=$(echo "$out" | grep -o 'paginationLabel[^<]*<[^<]*<[^<]*' | head -1 | sed 's/<[^>]*>//g' | tr -s ' ')
    first=$(echo "$out" | grep -o 'href="[^"]*/job/[^"]*"' | head -1)
    date=$(echo "$out" | grep -o 'class="jobDate[^>]*>[^<]*' | head -1 | sed 's/.*>//' | tr -s ' ')
    echo "  search $base -> $code | rows=$rows | $label | $first | date=$date"
  done
  echo "  rss     -> $(curl -s -m 20 -A "$UA" -o /dev/null -w '%{http_code}' "$host/services/rss/job/?locale=en_US&keywords=()")"
  echo "  sitemap -> $(curl -s -m 20 -A "$UA" "$host/sitemap.xml" | grep -o '<loc>' | wc -l | tr -d ' ') urls"
done
