#!/usr/bin/env bash
# Barcha modellarni barcha topshiriqlarda baholaydi (OpenRouter orqali).
#
#   ./scripts/run_all.sh                       # models.txt dagi hamma modellar
#   ./scripts/run_all.sh models.txt logs/run1  # boshqa ro'yxat / log papka
#   LIMIT=20 ./scripts/run_all.sh              # tez sinov: har topshiriqdan 20 ta (aralashtirib)
#
# Muhit o'zgaruvchilari (.env faylida ham bo'lishi mumkin; buyruq qatoridagisi ustun):
#   UZ_JUDGE   ochiq javoblar uchun hakam model (masalan, openrouter/anthropic/claude-opus-5.5)
#   UZ_SUITE   qaysi topshiriqlar: "core" (data/*.jsonl), "ext" (data/ext/*), "all" (core+ext, standart),
#              "turkic" (boshqa turkiy tillar, data/ext/turkic/*), "full" (all+turkic);
#              vergul bilan birlashtirish mumkin: "core,turkic"
#   LIMIT      har bir topshiriqdan nechta namuna (bo'sh = hammasi)
#   MAX_CONN   bir vaqtdagi so'rovlar soni (standart 16)
#   UZ_REASONING  thinking: off | on | minimal | low | medium | high | xhigh | max (bo'sh = provayder
#                 standarti). Har model uchun alohida: models.txt qatorida reasoning=<qiymat>.
#   UZ_SKIP_FILE  "model|topshiriq|dataset" qatorlari: shular o'tkazib yuboriladi (davom ettirish uchun)
#   UZ_PROMPT_LANG  ko'rsatmalar tili: uz (standart, reyting) | en (tajriba: -T lang=en)
#   UZ_MCQ_COT    test savollari: standart avval qadamma-qadam o'ylash, oxirida ANSWER: X;
#                 UZ_MCQ_COT=0 — eski shablon, faqat javob harfi (-T cot=false)
#   DRY_RUN=1  hech narsa ishga tushirmaydi: topshiriqlar ro'yxatini "topshiriq|dataset|args" qilib chiqaradi
set -uo pipefail
cd "$(dirname "$0")/.."

# .env: faqat hali berilmagan o'zgaruvchilarni o'rnatadi
if [[ -f .env ]]; then
  while IFS='=' read -r k v || [[ -n "$k" ]]; do
    [[ "$k" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] || continue
    v="${v%\"}"; v="${v#\"}"
    [[ -z "${!k:-}" && -n "$v" ]] && export "$k=$v"
  done < .env
fi

MODELS_FILE="${1:-models.txt}"
LOG_DIR="${2:-logs/run-$(date +%F_%H%M)}"
SUITE="${UZ_SUITE:-all}"
INSPECT=.venv/bin/inspect

in_suite() {  # in_suite core|ext|turkic
  local s=",$SUITE,"
  case "$1" in
    core|ext) [[ "$s" == *",$1,"* || "$s" == *,all,* || "$s" == *,full,* ]] ;;
    turkic)   [[ "$s" == *,turkic,* || "$s" == *,full,* ]] ;;
  esac
}
for part in ${SUITE//,/ }; do
  case "$part" in core|ext|all|turkic|full) ;; *) echo "Noma'lum UZ_SUITE: $part" >&2; exit 2 ;; esac
done

# "topshiriq|dataset|qo'shimcha -T argumentlar"
SPECS=()
if in_suite core; then
  SPECS+=("uz_mcq|data/mcq.jsonl|" "uz_qa|data/qa.jsonl|" "uz_open|data/open.jsonl|" "uz_translate|data/translate.jsonl|")
fi
if in_suite ext; then
  for f in data/ext/*.jsonl; do
    [[ -e "$f" ]] || continue
    case "$(basename "$f")" in
      flores_*) SPECS+=("uz_translate|$f|") ;;
      # TUMLU javoblari B harfiga og'gan (49%) — variantlar aralashtiriladi
      tumlu_*)  SPECS+=("uz_mcq|$f|shuffle_choices=true") ;;
      *)        SPECS+=("uz_mcq|$f|") ;;
    esac
  done
fi

# Boshqa turkiy tillardagi TUMLU — o'zbekcha natijani qo'shni tillar bilan solishtirish uchun
if in_suite turkic; then
  for f in data/ext/turkic/*.jsonl; do
    [[ -e "$f" ]] && SPECS+=("uz_mcq|$f|shuffle_choices=true")
  done
fi
if (( ${#SPECS[@]} == 0 )); then echo "Noma'lum UZ_SUITE: $SUITE" >&2; exit 2; fi
if [[ -n "${DRY_RUN:-}" ]]; then printf '%s\n' "${SPECS[@]}"; exit 0; fi

COMMON=(--log-dir "$LOG_DIR" --max-connections "${MAX_CONN:-16}" --fail-on-error 0.1)
# LIMIT bilan namunalar aralashtirib olinadi (aks holda faqat birinchi kategoriya sinaladi)
[[ -n "${LIMIT:-}" ]] && COMMON+=(--limit "$LIMIT" --sample-shuffle 42)
# Thinking: qiymat -> inspect argumentlari (faqat baholanayotgan modelga; hakamga ta'sir qilmaydi).
# models.txt qatoridagi reasoning=<qiymat> shu model uchun UZ_REASONING dan ustun.
reasoning_args() {
  case "$1" in
    "") ;;
    off) echo "-M reasoning_enabled=false" ;;   # OpenRouter: reasoning.enabled=false
    on)  echo "-M reasoning_enabled=true" ;;
    minimal|low|medium|high|xhigh|max) echo "--reasoning-effort $1" ;;
    *) return 1 ;;
  esac
}
reasoning_args "${UZ_REASONING:-}" >/dev/null || { echo "Noma'lum UZ_REASONING: $UZ_REASONING" >&2; exit 2; }
if [[ -n "${UZ_JUDGE:-}" ]]; then
  COMMON+=(--model-role "grader={model: $UZ_JUDGE, temperature: 0}")
else
  echo "OGOHLANTIRISH: UZ_JUDGE berilmagan — uz_open'da har bir model o'zini o'zi baholaydi." >&2
fi

echo "Log papka: $LOG_DIR"
failures=0
while IFS= read -r line || [[ -n "$line" ]]; do
  line="${line%%#*}"
  read -r model rest <<<"$line"       # qator: <model> [KEY=VALUE ...] [reasoning=<qiymat>]
  [[ -z "${model:-}" ]] && continue
  envs="" r="${UZ_REASONING:-}"
  for kv in $rest; do
    if [[ "$kv" == reasoning=* ]]; then r="${kv#reasoning=}"; else envs+=" $kv"; fi
  done
  if ! RARGS_STR=$(reasoning_args "$r"); then echo "Noma'lum reasoning: $r ($model)" >&2; exit 2; fi
  read -r -a RARGS <<<"$RARGS_STR"
  echo "=== $model ==="
  [[ -n "$r" ]] && echo "thinking: $r"
  for spec in "${SPECS[@]}"; do
    IFS='|' read -r task ds targs <<<"$spec"
    if [[ -n "${UZ_SKIP_FILE:-}" ]] && grep -qxF "$model|$task|$ds" "$UZ_SKIP_FILE" 2>/dev/null; then
      echo "--- $task ($ds): oldin bajarilgan, o'tkazib yuborildi"
      continue
    fi
    TARGS=(-T "dataset=$ds")
    [[ -n "$targs" ]] && TARGS+=(-T "$targs")
    [[ -n "${UZ_PROMPT_LANG:-}" && "$UZ_PROMPT_LANG" != uz ]] && TARGS+=(-T "lang=$UZ_PROMPT_LANG")
    [[ "$task" == uz_mcq && "${UZ_MCQ_COT:-}" == 0 ]] && TARGS+=(-T "cot=false")
    echo "--- $task ($ds${targs:+, $targs})"
    # shellcheck disable=SC2086  # envs ataylab bo'linadi: KEY=VALUE juftliklari
    if ! env ${envs:-} "$INSPECT" eval "uzbench/tasks.py@$task" "${TARGS[@]}" \
        --model "$model" "${COMMON[@]}" "${RARGS[@]}" </dev/null; then
      echo "XATO: $model / $task / $ds" >&2
      failures=$((failures + 1))
    fi
  done
done < "$MODELS_FILE"

.venv/bin/python scripts/report.py "$LOG_DIR" --by-category
if (( failures > 0 )); then
  echo "Muvaffaqiyatsiz ishga tushirishlar: $failures" >&2
  exit 1
fi
