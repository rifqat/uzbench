# data/ext — manbalar va litsenziyalar

Bu fayllar `scripts/import/all.sh` bilan asl manbalardan yaratilgan va o'zgartirilgan
(benchmark formatiga keltirilgan: savol/variantlar/javob harfi, tarjimaga ko'rsatma qo'shilgan,
takroriy variantli noaniq qatorlar olib tashlangan). Tarqatishda shu fayl birga bo'lishi kerak.

| Fayl | Manba | Litsenziya | Iqtibos |
|---|---|---|---|
| uzlib.jsonl | https://huggingface.co/datasets/tahrirchi/uzlib (https://github.com/tahrirchi/uzlib) | MIT | Tahrirchi, UzLiB |
| tumlu_uz.jsonl, tumlu_kaa.jsonl, turkic/tumlu_*.jsonl | https://huggingface.co/datasets/jafarisbarov/TUMLU-mini | CC-BY-4.0 | Isbarov et al., TUMLU (2025) |
| belebele_uz.jsonl | https://huggingface.co/datasets/facebook/belebele (uzn_Latn) | CC-BY-SA-4.0 | Bandarkar et al., The Belebele Benchmark (2023) |
| flores_en_uz.jsonl, flores_uz_en.jsonl | FLORES-200 devtest, https://dl.fbaipublicfiles.com/nllb/flores200_dataset.tar.gz | CC-BY-SA-4.0 | NLLB Team, No Language Left Behind (2022) |

`belebele_uz.jsonl` va `flores_*.jsonl` CC-BY-SA-4.0 asosidagi moslashtirilgan asarlar —
ular faqat CC-BY-SA-4.0 shartlari bilan tarqatilishi mumkin.

Ma'lum upstream muammolari (qoldirilgan): tumlu-uz-test-0408 savolida moslashtirish ro'yxati yo'q
(javob berib bo'lmaydi); tumlu-uz-test-0405 va 0423 bir xil savol.
