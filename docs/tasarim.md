# LaAI tasarım notu (22.12.2026)

**Amaç:** LAVİRA roket takımının raporlarını, OpenRocket dosyalarını ve kodlarını okuyan,
internetsiz çalışan, *yalnızca* bu belgelere dayanarak cevap verip kaynağını gösteren asistan.

## Değerlendirilen yollar

| Yol | Sonuç |
|---|---|
| Kendi küçük uygulamamız + Ollama | **Seçildi.** `.ork`, kod satırı ve kaynak denetimi bize özel. |
| Hazır arayüz (Open WebUI, AnythingLLM) | `.ork` okumaz, satır numarası veremez, kaynağı denetlemez. |

Model: Qwen3.5 9B (görsel okur, uzun bağlam, 8 GB VRAM). Gemma 4 12B VRAM'i aşar,
Qwen3.5 4B teknik sorularda zayıf kalır. Vektör modeli BGE-M3, sohbet modelinin VRAM'ini
yememesi için işlemcide çalışır.

## Akış

1. **Okuma** (`readers.py`): dosya -> konumlu parçalar (PDF sayfası, kod satırı, tablo satırı).
2. **Kayıt** (`store.py`): SQLite; vektör + kelime dizini (Türkçe harf sadeleştirme, `camelCase` bölme).
3. **Zenginleştirme** (`indexer.py`, arka planda): görsel sayfaları modele okutur, kod parçalarına
   Türkçe özet yazar. Soru gelirse arka plan işi durur, soru öne geçer.
4. **Cevap** (`qa.py`): arama -> satır numaralı bağlam -> cevap -> kaynak denetimi -> uygunluk denetimi
   (değer sorulan sisteme mi ait?). Bulunamazsa ya da uymazsa bir kez daha, daha geniş aranır.
   Cevap göründükten sonra belgeler arası çelişki ayrıca denetlenir.
5. **Arayüz** (`server.py`, `web/index.html`): yalnızca 127.0.0.1.

## Kurallar

- Cevap önce bilgiyi söyler, sonra kaynağı: dosya + satır ya da sayfa.
- Kaynak satırını model serbest yazmaz: `KAYNAK: K1 576-584` biçiminde verir, program bunu
  gerçekten okunan parçalara karşı denetler ve kullanıcıya kendisi yazar.
- İlgili kayıt yoksa model çağrılmaz: "Belgelerde bulunamadı."
- Okunamayan ya da desteklenmeyen dosya sessizce atlanmaz, listede görünür.
- Çalışırken internete çıkılmaz.

## Özellikle sınanacak durumlar

- Türkçe karakterli dosya adları ve Windows-1254 kodlu kaynak dosyalar
- Metinsiz (taranmış) PDF sayfası
- Değişen ya da silinen dosyanın eski bilgisinin cevaba karışmaması
- Belgelerde cevabı olmayan ama konusu yakın soru
- Aynı değer için çelişen iki belge
