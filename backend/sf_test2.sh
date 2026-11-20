#!/bin/bash
# SuccessFactors check 2: JSON search API (new sites), job rows + dates (classic sites), RSS dates. Output: ~/Downloads/sf_check2.txt
UA="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"
o=~/Downloads/sf_check2.txt; : > "$o"
BODY='{"locale":"en_US","pageNumber":0,"sortBy":"date","keywords":"","location":"","facetFilters":{},"brand":"","skills":[],"categoryId":0,"alertId":"","rcmCandidateId":""}'
for h in careers.wipro.com careers.hcltech.com; do
  echo "===== API $h" >> "$o"
  r=$(curl -s -m 40 -A "$UA" -X POST "https://$h/services/recruiting/v1/jobs" -H "Content-Type: application/json" -H "Accept: application/json" -H "Origin: https://$h" -H "Referer: https://$h/search/" -d "$BODY" -w "\n__HTTP %{http_code}")
  echo "$r" | tail -1 >> "$o"
  echo "$r" | head -c 2500 >> "$o"; echo >> "$o"
done
for h in jobs.gxo.com careers.ey.com; do
  echo "===== SEARCH $h" >> "$o"
  curl -s -m 40 -A "$UA" "https://$h/search/?q=&sortColumn=referencedate&sortDirection=desc&startrow=0" |
    tr '\n' ' ' | grep -o '<tr class="data-row.\{0,1500\}' | head -2 | sed 's/  */ /g' >> "$o"
  echo >> "$o"
  curl -s -m 40 -A "$UA" "https://$h/search/?q=&sortColumn=referencedate&sortDirection=desc&startrow=0" | tr '\n' ' ' | grep -o 'paginationLabel.\{0,200\}' | head -1 >> "$o"
  echo >> "$o"
done
for h in careers.wipro.com jobs.gxo.com; do
  echo "===== RSS dates $h" >> "$o"
  curl -s -m 40 -A "$UA" "https://$h/services/rss/job/?locale=en_US" | grep -o '<pubDate>[^<]*\|<link>[^<]*' | head -12 >> "$o"
done
echo done
