# İSG akademik takip · tarayıcı verisi

GitHub Actions üzerinde günde beş kez (Türkiye saatiyle 02:17, 04:17, 06:17, 12:17, 18:17) başsız Chromium çalışır ve üç dosya üretir:

| Dosya | İçerik |
|---|---|
| `data/ilan_gov.json` | ilan.gov.tr › Kamu-Akademik Personel ilanları: kurum, başlık, il, ilan kodu, yayın ve son başvuru tarihi, İSG geçen satırlar, ilan metni (ilk 9000 karakter). Son başvurusundan 120 gün sonra silinir. |
| `data/kktc_raw.json` | `kktc_targets.json`'daki KKTC üniversitelerinin münhal / kariyer sayfalarının metni ve sayfadaki ilan bağlantıları. |
| `data/kadro_raw.json` | `targets.json`'daki bölüm kadro sayfalarının metni ve sayfadaki kurum e-postaları. Her sayfa en fazla 6 günde bir yeniden okunur. |

06:47'deki Claude sabah görevi bu dosyaları okuyup [İSG Akademik Takip](https://claude.ai/artifact/H4vcME688PSm2YSqwe3nTw) sayfasını günceller.

## Elle çalıştırma

Actions › **Günlük tarama** › *Run workflow*.

Yerelde:

```bash
pip install -r requirements.txt
python -m playwright install chromium
cd scraper && python ilan_gov.py && python kadro.py
```

## Kurallar

- Sadece herkese açık sayfalar; giriş gerektiren hiçbir şey açılmaz.
- İstekler arasında 1,5–4 sn beklenir; bilinen ilanlar tekrar açılmaz.
- Bir kaynak açılmazsa iş kırmızı görünür ama elde edilen veri yine kaydedilir; `data/ilan_gov.json` içindeki `durum` alanı ne olduğunu söyler.
