#!/usr/bin/env bash
# Run all external-dataset importers -> data/ext/*.jsonl
# Usage: scripts/import/all.sh [--limit N]   (extra args are passed to every importer)
set -euo pipefail
cd "$(dirname "$0")/../.."
PY=${PY:-.venv/bin/python}
D=scripts/import
status=0
run() { echo "== $*"; "$PY" "$@" || { echo "!! failed: $*" >&2; status=1; }; }
run $D/uzlib.py    --out data/ext/uzlib.jsonl "$@"
run $D/tumlu.py    --out data/ext/tumlu_uz.jsonl  --lang uzbek "$@"
run $D/tumlu.py    --out data/ext/tumlu_kaa.jsonl --lang karakalpak "$@"
# Boshqa turkiy tillar (taqqoslash uchun) -> data/ext/turkic/
for l in kazakh:kk kyrgyz:ky turkish:tr azerbaijani:az tatar:tt crimean-tatar:crh uyghur:ug; do
  run $D/tumlu.py --out "data/ext/turkic/tumlu_${l#*:}.jsonl" --lang "${l%%:*}" "$@"
done
run $D/belebele.py --out data/ext/belebele_uz.jsonl "$@"
run $D/flores.py   --out 'data/ext/flores_{pair}.jsonl' "$@"
exit $status
