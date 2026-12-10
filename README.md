# uzbench — o'zbekcha LLM benchmark

[inspect_ai](https://inspect.aisi.org.uk/) asosida. Barcha modellar (ochiq va yopiq) **OpenRouter** orqali bir xil sharoitda baholanadi.

Ommaviy reyting: **https://aichat.rifqat.uz/uzbench/** · Model taklif qilish: [GitHub issue](https://github.com/rifqat/uzbench/issues/new)

## O'rnatish

```bash
git clone https://github.com/rifqat/uzbench && cd uzbench
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env        # OPENROUTER_API_KEY ni kiriting
```

## Ishga tushirish

```bash
# 1) Tez sinov: har topshiriqdan 5 ta namuna
LIMIT=5 ./scripts/run_all.sh

# 2) To'liq baholash (models.txt dagi barcha modellar, barcha topshiriqlar)
./scripts/run_all.sh

# 3) Faqat o'z topshiriqlaringiz (data/*.jsonl) yoki faqat tashqi datasetlar (data/ext/*)
UZ_SUITE=core ./scripts/run_all.sh
UZ_SUITE=ext  ./scripts/run_all.sh

# Bitta model, bitta topshiriq
.venv/bin/inspect eval uzbench/tasks.py@uz_open --model openrouter/openai/gpt-6.1-sol \
    --model-role grader=openrouter/anthropic/claude-opus-5.5

# Natijalar jadvali va javoblarni ko'rish
.venv/bin/python scripts/report.py logs/run-... --by-category
.venv/bin/inspect view --log-dir logs/run-...        # brauzerda har bir javob va baho
```

## Reyting sayti (`site/`)

Sayt statik: API'ga murojaat qilmaydi, faqat `site/data.json` faylini o'qiydi. Modellar faqat `run_all.sh` paytida bir marta chaqiriladi.

```bash
./scripts/run_all.sh                                        # 1) baholash (OpenRouter, pullik qism)
.venv/bin/python scripts/export_site.py logs/run-...        # 2) loglar -> site/data.json (bepul)
#    site/ papkani istalgan statik hostingga joylang (GitHub Pages, Netlify, ...)
```

**Versiyalar.** Har eksport yangi versiya bo'ladi (`v1`, `v2`, ...). Saytdagi oldingi `data.json` `site/versions/<nomi>.json` ga arxivlanadi. Saytda quyidagilar ko'rinadi:
- versiya belgisi va "nima yangi" izohi;
- har model yonida o'rin o'zgarishi (▲▼, "yangi");
- versiyalar tarixi. Eski versiya `?v=v1` manzilida ochiladi.

```bash
.venv/bin/python scripts/export_site.py logs/run-... --version v2 --note "Turkiy tillar qo'shildi"
```

`--version` berilmasa, keyingi raqam olinadi. Shu nom bilan qayta eksport qilinsa, tarix o'zgarmaydi. Demo va haqiqiy natijalar bir-biriga solishtirilmaydi.

Saytga faqat to'liq baholash chiqadi. `LIMIT` yoki `--limit` bilan qilingan loglarni eksport rad etadi; baribir chiqarish uchun `--allow-partial` bering, shunda saytda ogohlantirish chiqadi.

Hozirgi `site/data.json` va `site/versions/v1.json` dizayn uchun namuna (`"demo": true`, saytda ogohlantirish chiqadi). Birinchi haqiqiy eksportdan oldin ularni o'chiring: `rm -r site/data.json site/versions`.

Modellar ro'yxati `models.txt`da (ID'lar: <https://openrouter.ai/models>).

## Admin panel (`admin/`)

Baholashni brauzerdan boshqarish uchun:
- OpenRouter kalitini kiritish;
- modellarni qo'shish va o'chirish;
- narx taxmini bilan baholashni boshlash, kuzatish, to'xtatish va davom ettirish;
- natijani saytdagi bilan solishtirib, GitHub Pages'ga e'lon qilish.

Panel serverda ishlaydi va **faqat 127.0.0.1 da** tinglaydi.

```bash
.venv/bin/python -m admin set-password      # bir marta: admin paroli (kamida 12 belgi)
.venv/bin/python -m admin serve             # http://127.0.0.1:8086
.venv/bin/inspect view --log-dir logs --port 7575   # ixtiyoriy: batafsil loglar
```

O'z kompyuteringizdan SSH tunnel orqali oching:

```bash
ssh -L 8086:127.0.0.1:8086 -L 7575:127.0.0.1:7575 <server>
```

Keyin brauzerda `http://127.0.0.1:8086` manzilini oching, login `admin`. Telefondan ham kirish kerak bo'lsa, Tailscale qulay: port ochmaydi, panelni faqat sizning qurilmalaringiz ko'radi.

**Teskari proksi orqali.** Panelni domen yo'li ostida ham ochish mumkin, masalan `/uzbench/admin/`. Proksi ikki narsa qilishi kerak:
- prefiksni olib tashlab, so'rovni `127.0.0.1:8086` ga uzatish;
- `X-Forwarded-Prefix: /uzbench/admin` sarlavhasini qo'shish.

Panel aynan shu qiymatni taniydi. Shunda havolalarga prefiks qo'shiladi, sessiya cookie'si esa `Secure` bo'lib, faqat shu yo'lga beriladi. Bunday yo'lni albatta IP manzil bo'yicha cheklang, masalan nginx'da `allow ...; deny all;`.

**Xavfsizlik.**
- OpenRouter kaliti `admin_data/apikey.enc` da shifrlangan. U brauzerga, loglarga va saytga chiqmaydi, faqat baholash jarayoniga muhit o'zgaruvchisi sifatida beriladi.
- `admin_data/` git'ga qo'shilmaydi, ruxsatlari 700/600.
- Himoya choralari: CSRF tokenlari, 5 marta noto'g'ri paroldan keyin 15 daqiqalik blok, 8 soatlik sessiya va qat'iy CSP.
- Benchmark uchun OpenRouter'da **alohida, limitli kalit** oching. Byudjet chegarasi shu kalitning sarfidan hisoblanadi.

**Baholash.**
- Panel `scripts/run_all.sh` ni ishga tushiradi, natija `logs/panel-<sana>/` papkasiga yoziladi (`run.json`, `run.out`, `*.eval`).
- Boshlashdan oldin narx taxmini ko'rsatiladi. Taxmin byudjetdan yoki oylik limitdan oshsa, boshlab bo'lmaydi.
- Ishlash paytida kalit sarfi kuzatiladi: byudjet tugasa, baholash to'xtatiladi.
- To'xtatilgan baholash davom ettirilganda tugagan topshiriqlar qayta bajarilmaydi (`UZ_SKIP_FILE`).
- Panel o'chib qolsa ham baholash davom etadi, qayta ishga tushganda kuzatuv tiklanadi.
- Birinchi narx taxmini o'rtacha token sonidan hisoblanadi va qo'pol bo'ladi. Har baholashdan keyin haqiqiy tokenlar saqlanadi va keyingi taxmin aniqlashadi.

**Modellar** `models.txt` da qoladi, buyruq qatoridagi `run_all.sh` ham shuni ishlatadi. O'chirilgan model `# off: ...` ko'rinishida saqlanadi.

**Thinking.** Yangi baholashda butun baholash uchun bitta rejim tanlanadi:
- **Eng past.** Thinking'ni o'chirsa bo'ladigan modelda u o'chiriladi. O'chirib bo'lmaydigan modelga uning eng past darajasi beriladi, odatda `low`.
- **Yuqori.** Hamma modelga `high` beriladi. Darajalari bo'lmagan modelda thinking shunchaki yoqiladi.

Har model kartochkasida "Avto" turadi, u shu rejimga moslanadi. Uning o'rniga qo'lda aniq qiymat tanlash ham mumkin.
- Ro'yxatda faqat shu model qo'llaydigan qiymatlar chiqadi. Ular OpenRouter'ning `reasoning` ma'lumotidan olinadi: thinking majburiymi va qaysi darajalar qo'llanadi.
- Modellar sahifasida modelning doimiy sozlamasini saqlash mumkin. U `models.txt` da `reasoning=<qiymat>` bo'lib yoziladi.

E'londan oldin uch holatda ogohlantirish chiqadi:
- qo'lda tanlangan qiymat rejimdan farq qilsa;
- thinking "o'chiq" deb belgilangan model baribir thinking tokenlarini ishlatgan bo'lsa;
- yangi versiyaning rejimi saytdagi versiyanikidan boshqacha bo'lsa.

Saytda har model nomi ostida uning thinking sozlamasi yoziladi.

**E'lon qilish.**
- Panel `export_site.py` bilan `site/` ni yangilaydi. `site/` statik sayt bo'lib, uni istalgan veb-server to'g'ridan-to'g'ri berishi mumkin. Shunda e'lon darhol ko'rinadi. Saytdagi manzillar nisbiy, shuning uchun ichki yo'l ostida ham ishlaydi, masalan `/uzbench/`.
- GitHub Pages ixtiyoriy: Sozlamalarda repo kiritilsa, panel u yerga ham push qiladi.
- Push uchun alohida deploy kalit ishlatiladi: Sozlamalar → "Deploy kalit yaratish". Uning ochiq qismini GitHub repo → Settings → Deploy keys ga qo'shing va *Allow write access* belgisini yoqing. So'ng Settings → Pages bo'limida `gh-pages` branchini tanlang.
- Sinov (`LIMIT`) va mockllm baholashlarini saytga chiqarib bo'lmaydi.
- Birinchi haqiqiy e'londa saytdagi namuna ma'lumotlar `admin_data/demo_backup/` ga ko'chiriladi.

## Topshiriqlar (`uzbench/tasks.py`)

| Topshiriq | Nima | Baholash |
|---|---|---|
| `uz_mcq` | Test savollari (A/B/C/D) | `choice` — aniqlik. Standart: avval o'ylab, oxirida `ANSWER: X`; `-T cot=false` — faqat harf |
| `uz_qa` | Qisqa javob (son, so'z, ibora) | o'zbekcha apostroflarni normallashtirib moslik; `target` bir nechta variant bo'lishi mumkin |
| `uz_open` | Ochiq javob (yozish, tushuntirish, xulosa, ko'rsatma) | LLM-hakam: C=1, P=0.5, I=0. O'zbek tilida bo'lmagan javob = I |
| `uz_translate` | Tarjima | chrF++ (0–1) |

Barcha natijalar `category` bo'yicha ham hisoblanadi.

## Datasetlar

**O'zingiznikilar** — `data/*.jsonl` (hozir namuna sifatida bir nechtadan). Format:

```json
{"id": "mcq-001", "category": "geografiya", "source": "handmade", "input": "Savol...", "choices": ["...", "..."], "target": "B"}
{"id": "qa-001",  "category": "matematika", "source": "handmade", "input": "Savol...", "target": ["12", "o'n ikki"]}
{"id": "open-001","category": "yozish",     "source": "handmade", "input": "Topshiriq...", "target": "Yaxshi javob mezoni..."}
```

`uz_open` uchun `target` — hakamga beriladigan **mezon** (to'g'ri javobning o'zi emas). Yangi fayl qo'shsangiz: `-T dataset=data/mening.jsonl`.

**Tashqi** — `data/ext/` (`scripts/import/all.sh` bilan qayta yaratiladi):

| Fayl | Manba | Qator | Litsenziya |
|---|---|---|---|
| `uzlib.jsonl` | tahrirchi/uzlib — o'zbek tili imlosi/leksikasi (81% — `correct_word`) | 1861 | MIT |
| `tumlu_uz.jsonl` | TUMLU-mini — maktab fanlari (7 fan × 100) | 700 | CC-BY-4.0 |
| `tumlu_kaa.jsonl` | TUMLU-mini — qoraqalpoqcha (5 fan) | 214 | CC-BY-4.0 |
| `belebele_uz.jsonl` | facebook/belebele uzn_Latn — matnni tushunish | 898 | CC-BY-SA-4.0 |
| `flores_en_uz.jsonl`, `flores_uz_en.jsonl` | FLORES-200 devtest — tarjima | 1012 + 1012 | CC-BY-SA-4.0 |

**Boshqa turkiy tillar** — `data/ext/turkic/` (TUMLU-mini, CC-BY-4.0). O'zbekcha natijani qo'shni tillar bilan solishtirish uchun; o'zbekcha reytingga qo'shilmaydi, alohida ishga tushiriladi: `UZ_SUITE=turkic ./scripts/run_all.sh` (yoki hammasi birga: `UZ_SUITE=full`).

| Fayl | Til | Savol | Fanlar |
|---|---|---|---|
| `tumlu_kk.jsonl` | qozoq | 796 | 8 |
| `tumlu_ky.jsonl` | qirg'iz | 741 | 8 |
| `tumlu_tr.jsonl` | turk | 891 | 9 |
| `tumlu_az.jsonl` | ozarbayjon | 700 | 7 |
| `tumlu_tt.jsonl` | tatar | 792 | 8 |
| `tumlu_crh.jsonl` | qrim-tatar | 343 | 7 |
| `tumlu_ug.jsonl` | uyg'ur | 485 | 5 |

Eslatma: TUMLU tillari parallel emas — har bir tilda savollar va fanlar har xil, shuning uchun tillararo solishtirish taxminiy. Asl manbadagi sifat ham har xil (masalan, turkchada kimyoviy formulalarning indekslari yo'qolgan); buzuq va noaniq qatorlar import paytida olib tashlanadi.

Takroriy variantli noaniq qatorlar import paytida olib tashlanadi. TUMLU javoblari B harfiga og'gan (49%), shuning uchun `run_all.sh` uning variantlarini aralashtiradi (`-T shuffle_choices=true`). Manbalar va iqtiboslar: `data/ext/NOTICE.md` (tarqatishda birga bo'lsin).

## Muhim eslatmalar

- **Hakam modeli** baholanayotgan modellar ro'yxatida bo'lmagani ma'qul (o'z javobini yuqori baholashga moyil). `uz_open` natijalaridan bir qismini `inspect view`da qo'lda tekshiring.
- **Thinking (reasoning)**: provayderlarning standart darajalari juda har xil. Masalan, GLM va Kimi `max` darajada ishlaydi, GPT `medium` darajada, Gemma esa umuman thinking'siz. Shuning uchun darajani har doim aniq bering. Qiymatni `models.txt` qatoriga yozish mumkin, masalan `openrouter/z-ai/glm-5.4 reasoning=low`, yoki hamma modellar uchun `UZ_REASONING=low` deb berish mumkin. Ruxsat etilgan qiymatlar: `off`, `on`, `minimal`, `low`, `medium`, `high`, `xhigh`, `max`. Qatordagi qiymat `UZ_REASONING` dan ustun turadi. `off` OpenRouter'ga `reasoning.enabled=false` yuboradi; bu faqat thinking'ini o'chirsa bo'ladigan modellarda ishlaydi. Thinking tokenlari `max_tokens` ga kiradi (8192). `report.py` kesilgan javoblar sonini ko'rsatadi.
- **temperature=0** faqat uni qo'llab-quvvatlaydigan modellarda ishlaydi (reasoning modellarda OpenRouter e'tiborsiz qoldiradi). Hakam ham `temperature=0` bilan chaqiriladi.
- **Test savollarida o'ylash (CoT)**: standart shablonda model avval qadamma-qadam o'ylaydi, oxirgi qatorda `ANSWER: X` yozadi. Oldingi "faqat javobni yozing" shablonida ba'zi modellar talabni buzib o'ylab yozardi, boshqalari bo'ysunardi. Natijada "Bilim" balli bilimni emas, shu xulqni o'lchardi: farq 12 ballgacha, turkiy tillarda 18 ballgacha yetgan. Eski shablon: `-T cot=false` yoki `UZ_MCQ_COT=0`. CoT test javoblarini ~4–6 baravar uzaytiradi.
- **Prompt tili**: ko'rsatmalar o'zbekcha. `-T lang=en` (yoki `UZ_PROMPT_LANG=en`) ularni inglizchaga almashtiradi, bu faqat tajriba uchun. Tajribada prompt tilining o'zi ballga deyarli ta'sir qilmadi, farq shovqin ichida qoldi. Bir xil savollarda baholashlarni solishtirish: `scripts/compare_runs.py uz=logs/A en=logs/B`.
- **Baholash qoidalari**: test javobi `ANSWER: B` formatida bo'lishi kerak (format ham sinovning bir qismi). `uz_qa` lotin yozuvini talab qiladi; sonlar (`60 000` = `60000`), apostroflar (o‘ = oʻ = o') va `Javob:` prefiksi normallashtiriladi.
- **O'RTACHA** ustuni biror topshiriq bajarilmagan bo'lsa bo'sh (NaN) qoladi, shunda modellar faqat teng sharoitda solishtiriladi.
- **Narx**: to'liq tashqi to'plam ~5700 namuna × model soni. Avval `LIMIT=20` bilan sinang.
- **Ifloslanish**: Belebele/FLORES ommaviy — ba'zi modellar ularni o'qitishda ko'rgan bo'lishi mumkin. Eng ishonchli natija — o'zingiz yozgan `data/*.jsonl`.
