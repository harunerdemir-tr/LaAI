"""Model gerektirmeyen denetimler: okuma, arama, kaynak ve sayı doğrulama."""
import os
import time
import zipfile

import numpy as np
import pytest

from laai import qa, readers, store
from laai.indexer import Dizinleyici

ORK = """<?xml version='1.0' encoding='utf-8'?>
<openrocket version="1.9"><rocket><name>LAVİRA-1</name><subcomponents><stage><name>Sustainer</name><subcomponents>
<nosecone><name>Burun</name><length>0.35</length><shape>ogive</shape><material type="bulk" density="1850.0">Fiberglass</material></nosecone>
<bodytube><name>Alt gövde</name><length>1.2</length><radius>auto 0.057</radius>
<motormount><motor configid="a"><manufacturer>Cesaroni</manufacturer><designation>M1400</designation><length>0.7</length></motor></motormount>
<subcomponents><parachute><name>Ana paraşüt</name><cd>1.5</cd><deployaltitude>600.0</deployaltitude></parachute></subcomponents></bodytube>
</subcomponents></stage></subcomponents></rocket>
<simulations><simulation status="uptodate"><name>Rüzgarlı</name><conditions><launchrodlength>6.0</launchrodlength></conditions>
<flightdata maxaltitude="3127.4" launchrodvelocity="28.6"><databranch name="Sustainer" types="Time,Altitude,Stability margin calibers">
<event time="0.4" type="launchrod"/><datapoint>0,0,NaN</datapoint><datapoint>0.4,5.8,2.1</datapoint><datapoint>24,3127.4,3.2</datapoint>
</databranch></flightdata></simulation></simulations></openrocket>"""


def sahte_gom(metinler):
    v = np.zeros((len(metinler), 256), np.float32)
    for i, m in enumerate(metinler):
        for k in store.sadelestir(m).split():
            v[i, sum(map(ord, k)) % 256] += 1
    return v


@pytest.fixture
def ortam(tmp_path, monkeypatch):
    monkeypatch.setattr("laai.ollama.gom", sahte_gom)
    belgeler = tmp_path / "belgeler"
    belgeler.mkdir()
    depo = store.Depo(tmp_path / "t.db")
    dizin = Dizinleyici(depo, belgeler)
    sayac = iter(range(1, 100))

    def yaz(ad, icerik):
        p = belgeler / ad
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(icerik if isinstance(icerik, bytes) else icerik.encode())
        t = time.time() - 1000 + next(sayac)  # her yazış farklı ve yeterince eski bir zaman taşısın
        os.utime(p, (t, t))
        return p
    return depo, dizin, yaz


def test_kod_satir_numaralari_korunur():
    kod = "\n".join(f"int x{i} = {i};" if i % 9 else "" for i in range(1, 701))
    asil = kod.splitlines()
    gorulen = set()
    for p in readers.kod_bol(kod):
        satirlar = p.metin.split("\n")
        assert len(satirlar) == p.son - p.bas + 1
        for n, s in enumerate(satirlar):
            assert s == asil[p.bas + n - 1]
            gorulen.add(p.bas + n)
    assert gorulen == set(range(1, 701))


def test_windows1254_kaynak_dosya(tmp_path):
    p = tmp_path / "şema.ino"
    p.write_bytes("// Sıcaklık ölçümü ğüşiöç".encode("cp1254"))
    assert "Sıcaklık ölçümü ğüşiöç" in readers.oku(p).parcalar[0].metin


@pytest.mark.parametrize("bicim", ["zip", "xml"])
def test_ork(tmp_path, bicim):
    p = tmp_path / "r.ork"
    if bicim == "zip":
        with zipfile.ZipFile(p, "w") as z:
            z.writestr("rocket.ork", ORK)
    else:
        p.write_text(ORK, encoding="utf-8")
    t = "\n".join(x.metin for x in readers.oku(p).parcalar)
    for beklenen in ("En yüksek irtifa (apogee): 3127.4 m", "Rampadan çıkış hızı: 28.6 m/s", "0.35 m (350 mm)",
                     "0.057 m (57 mm) [otomatik]", "Cesaroni", "Açılma irtifası: 600 m", "Stability margin calibers=2.1"):
        assert beklenen in t


def test_openrocket_csv_ozeti(tmp_path):
    p = tmp_path / "ucus.csv"
    p.write_text("# Sim\n# Time (s),Altitude (m)\n0,0\n# Event APOGEE occurred at t=2 seconds\n1,50\n2,80\n3,20\n",
                 encoding="utf-8")
    ozet = readers.oku(p).parcalar[0].metin
    assert "Altitude (m)" in ozet and "en büyük 80 (zaman=2)" in ozet and "APOGEE" in ozet


def test_taranmis_pdf_gorsel_isine_gider(tmp_path):
    import pymupdf
    from PIL import Image
    r = tmp_path / "r.png"
    Image.new("RGB", (600, 800), "white").save(r)
    d = pymupdf.open()
    d.new_page().insert_text((72, 72), "Bu sayfada yeterince uzun, duz okunabilir bir metin bulunuyor.")
    d.new_page().insert_image(pymupdf.Rect(0, 0, 595, 842), filename=str(r))
    d.save(tmp_path / "a.pdf")
    o = readers.oku(tmp_path / "a.pdf")
    assert [(g.no, g.tam) for g in o.gorseller] == [(2, True)]
    assert o.parcalar[0].bas == 1
    assert readers.gorsel_al(tmp_path / "a.pdf", 2)[:2] == b"\xff\xd8"


def test_turkce_ek_ve_degisken_adi_bulunur(ortam):
    depo, dizin, yaz = ortam
    yaz("a.cs", "void telemetriPaketi() { }")
    yaz("b.cs", "void baska() { }")
    dizin.tara()
    b = depo.ara(np.ones(256), "TELEMETRİSİNİN sırası")
    assert [x.yol for x in b if x.kelime] == ["a.cs"]


def test_degisen_ve_silinen_dosya_eski_bilgi_birakmaz(ortam):
    depo, dizin, yaz = ortam
    yaz("n.txt", "irtifa 500 metre")
    dizin.tara()
    p = yaz("n.txt", "irtifa 600 metre")
    dizin.tara()
    assert [b.metin for b in depo.ara(np.ones(256), "irtifa")] == ["irtifa 600 metre"]
    p.unlink()
    dizin.tara()
    assert depo.ara(np.ones(256), "irtifa") == [] and depo.dosyalar() == []


def test_desteklenmeyen_ve_bozuk_dosya_gorunur(ortam):
    depo, dizin, yaz = ortam
    yaz("a.dwg", "x")
    yaz("b.pdf", "pdf degil")
    dizin.tara()
    assert {d["yol"]: d["durum"] for d in depo.dosyalar()} == {"a.dwg": "desteklenmiyor", "b.pdf": "hata"}


def blok(no=1, yer="satir", bas=560, son=620, yol="arayuz/X.cs"):
    return qa.Blok(no, yol, "kod", yer, bas, son, "", "")


def test_kaynak_cozme():
    govde, k = qa.kaynaklari_coz("1. Sıcaklık\n2. Nem [K1]\n\nKAYNAK: K1 576-584; K2",
                                 [blok(), blok(2, "sayfa", 7, 7, "r.pdf")])
    assert govde == "1. Sıcaklık\n2. Nem"
    assert [x["konum"] for x in k] == ["576. satırdan itibaren (576-584)", "7. sayfa"]
    assert k[0]["ad"] == "X.cs"


@pytest.mark.parametrize("satir,beklenen", [
    ("KAYNAK: K1 610-900", [(610, 620)]),       # taşan aralık kırpılır
    ("KAYNAK: K1 10-20", [(560, 620)]),         # uydurma satır kabul edilmez
    ("KAYNAK: K9 576", []),                     # olmayan belge
    ("**KAYNAK:** K1 576-580, 600", [(576, 580), (600, 600)]),
    ("KAYNAK: K1 (satır 576-580)", [(576, 580)]),
    ("KAYNAK: K1, K2", [(560, 620)]),
    ("cevap", []),
])
def test_kaynak_denetimi(satir, beklenen):
    _, k = qa.kaynaklari_coz(satir, [blok()])
    assert [(x["bas"], x["son"]) for x in k] == beklenen


K1 = 'K1 | açılma irtifası | "İkinci ayrılma 600 metre" | 600 metre\n'


@pytest.mark.parametrize("metin,beklenen", [
    (K1 + 'K2 | açılma irtifası | "ANA_IRTIFA = 550.0" | 550 m', "r.pdf dosyasında 600 metre, u.ino dosyasında 550 m"),
    (K1 + 'K2 | açılma irtifası | "ANA_IRTIFA = 700" | 700 m', ""),    # alıntı uydurma
    (K1 + 'K3 | açılma irtifası | "panel7.Width = 550" | 550 m', "r.pdf dosyasında 600 metre, x.cs dosyasında 550 m"),
    (K1 + 'K3 | açılma irtifası | "ANA_IRTIFA = 550.0" | 550 m', ""),  # alıntı o dosyada değil
    (K1 + 'K2 | pin | "pinMode(26" | 26', ""),                         # başka büyüklük
    (K1 + 'K2 | açılma irtifası | "0.6 km" | 0.6 km', ""),             # yalnızca birim farklı
    (K1 + 'K2 | açılma irtifası | "ANA_IRTIFA = 550.0" | 550 m (kod farklı, K1 geçerli)', "r.pdf dosyasında 600 metre, u.ino dosyasında 550 m"),
    (K1 + 'K2 | açılma irtifası | "ANA_IRTIFA = 550.0" | 550 m (bu ayrılma değil)', ""),
    ("yok", ""),
])
def test_fark_dogrulanir(metin, beklenen):
    blk = [qa.Blok(1, "a/r.pdf", "metin", "sayfa", 2, 2, "", "İkinci ayrılma 600 metre"),
           qa.Blok(2, "b/u.ino", "kod", "bolum", 1, 1, "", "ANA_IRTIFA = 550.0; pinMode(26); // 0.6 km"),
           qa.Blok(3, "c/x.cs", "kod", "bolum", 1, 1, "", "panel7.Width = 550;")]
    assert qa.farki_coz(metin, blk) == beklenen


PAKET = ("Roket aviyonik sistemi (Ana UKB) tarafından 5 Hz frekansta iletilen 78 byte uzunluğundaki paketler ile görev yükü "
         "tarafından iletilen 51 byte uzunluğundaki paketler alınmaktadır.")


@pytest.mark.parametrize("soru, cevap, metin, karisik", [
    ("Özgün UKB telemetri paketi kaç byte?", "51 byte", PAKET, True),
    ("Görev yükünün paketi kaç byte?", "51 byte", PAKET, False),
    ("Ana UKB paketi kaç byte?", "78 byte", PAKET, False),
    ("Ana paraşüt hangi irtifada açılıyor?", "500 metre", "İkincil paraşüt 500 metre irtifada açılır", False),
    ("Ana paraşütün çapı ne?", "90 cm", "Birincil paraşütün çapı 90 cm olarak seçildi", True),
    ("Roketin boyu ne?", "30 cm", "görev yükü 30 cm", False),
    ("Özgün UKB hangi frekansta?", "433 MHz", "Haberleşme 433 MHz bandındadır", False),
])
def test_baska_sistemin_degeri_yakalanir(soru, cevap, metin, karisik):
    b = qa.Blok(1, "r.pdf", "metin", "sayfa", 1, 1, "", metin)
    assert bool(qa.baskasinin_mi(soru, cevap, [b])) is karisik


@pytest.mark.parametrize("cevap, yok", [
    ("BULUNAMADI", True),
    ("LoRa modülünün çıkış gücü belgelerde belirtilmemiştir, bu nedenle BULUNAMADI.", True),
    ("Yedek bilgisayarın modeli BELGELER içinde bulunamadı.", True),
    ("Ana paraşüt 550 metre irtifada açılır.", False),
    ("Hatalı paket, alan sayısı 9 değilse algılanır.", False),
])
def test_yok_cevabi_taninir(cevap, yok):
    assert qa.yok_mu(cevap) is yok


def test_es_adlar_soruya_eklenir():
    assert "ikincil paraşüt = ikinci ayrılma" in qa.es_adlar("Ana paraşüt hangi irtifada açılıyor?")
    assert "birincil" not in qa.es_adlar("Ana paraşüt hangi irtifada açılıyor?")
    assert qa.es_adlar("Roketin boyu ne?") == ""


def test_cevapta_gecmeyen_buyukluk_uyarilmaz():
    blk = [qa.Blok(1, "a/r.pdf", "metin", "sayfa", 2, 2, "", "İkinci ayrılma 600 metre"),
           qa.Blok(2, "b/u.ino", "kod", "bolum", 1, 1, "", "ANA_IRTIFA = 550.0;")]
    m = K1 + 'K2 | açılma irtifası | "ANA_IRTIFA = 550.0" | 550 m'
    assert qa.farki_coz(m, blk, cevap="Motor M2020 tipidir.") == ""
    assert qa.farki_coz(m, blk, cevap="600 metrede açılır.")


def test_farkli_birimler_celiski_sayilmaz():
    blk = [qa.Blok(1, "r.pdf", "metin", "sayfa", 2, 2, "", "İkinci ayrılma 600 metre"),
           qa.Blok(2, "l.ork", "metin", "bolum", 1, 1, "", "apogee süresi 24.6 s, çap 600000 mm")]
    m = K1.replace("ayrılma irtifası", "x") + 'K2 | x | "apogee süresi 24.6 s" | 24.6 saniye\nK2 | x | "çap 600000 mm" | 600000 mm'
    assert qa.farki_coz(m, blk, tek_deger=True) == ""


def test_uyumsuz_cevap_gosterilmez(ortam, monkeypatch):
    depo, dizin, yaz = ortam
    yaz("a.md", "görev yükü paketi 51 byte")
    dizin.tara()
    monkeypatch.setattr("laai.config.EN_AZ_BENZERLIK", 0)
    istemler = []

    def sahte(mesajlar, dusun=False, en_cok=0, sicaklik=0):
        istemler.append(mesajlar[-1]["content"])
        yield "metin", 'İNCELEME: "görev yükü paketi 51 byte"\nCEVAP: Özgün UKB paketi 51 byte.\nKAYNAK: K1'
        yield "bitti", {}
    monkeypatch.setattr("laai.ollama.sohbet", sahte)
    son = [o for o in qa.cevapla(depo, "Özgün UKB paketi kaç byte?") if o["tur"] == "son"]
    assert len(son) == 1 and not son[0]["bulundu"] and "yakın bilgi" in son[0]["uyarilar"][0]
    assert any("Önceki denemede yanlış" in i for i in istemler)


def test_elenen_cevap_not_olarak_gosterilir(ortam, monkeypatch):
    depo, dizin, yaz = ortam
    yaz("a.md", "görev yükü paketi 51 byte")
    dizin.tara()
    monkeypatch.setattr("laai.config.EN_AZ_BENZERLIK", 0)

    def sahte(mesajlar, dusun=False, en_cok=0, sicaklik=0):
        ikinci = "Önceki denemede yanlış" in mesajlar[-1]["content"]
        yield "metin", "CEVAP: BULUNAMADI" if ikinci else 'İNCELEME: "görev yükü paketi 51 byte"\nCEVAP: Paket 51 byte.\nKAYNAK: K1'
        yield "bitti", {}
    monkeypatch.setattr("laai.ollama.sohbet", sahte)
    son = [o for o in qa.cevapla(depo, "Özgün UKB paketi kaç byte?") if o["tur"] == "son"][-1]
    assert son["cevap"] == qa.BULUNAMADI and not son["bulundu"]
    assert "Paket 51 byte." in son["uyarilar"][0] and son["kaynaklar"][0]["ad"] == "a.md"


def test_tek_degerde_ad_farki_onemsiz():
    blk = [qa.Blok(1, "a/r.pdf", "metin", "sayfa", 2, 2, "", "İkinci ayrılma 600 metre"),
           qa.Blok(2, "b/u.ino", "kod", "bolum", 1, 1, "", "ANA_IRTIFA = 550.0;")]
    metin = K1 + 'K2 | ana paraşüt | "ANA_IRTIFA = 550.0" | 550 m'
    assert qa.farki_coz(metin, blk) == ""
    assert "550 m" in qa.farki_coz(metin, blk, tek_deger=True)


def test_sabit_degerleri_ve_dosya_adlari_eklenir():
    kod = {1: "#define ATES_PIN 25", 2: "const float APOGEE_FARK = 8.0;", 3: "if (fark > APOGEE_FARK) digitalWrite(ATES_PIN, HIGH);"}
    b = qa.Blok(3, "x/u.ino", "kod", "satir", 1, 3, "", "", kod)
    assert qa.cevabi_duzelt("K3 kodunda `ATES_PIN` (25) `APOGEE_FARK` aşılınca ateşlenir.", [b]) == (
        "u.ino kodunda `ATES_PIN` (25) `APOGEE_FARK` aşılınca ateşlenir.\n\nKoddaki değerler: `APOGEE_FARK` = 8.0")
    assert qa.cevabi_duzelt("`HIC_YOK` kullanılır", [b]) == "`HIC_YOK` kullanılır"


def test_tekrar_dongusu_yakalanir():
    cumle = "K1 belgesinde ikinci ayrılma 600 metre irtifada denirken K3 belgesinde açılma irtifası 550 m yazılmıştır, bu ifade daha ayrıntılıdır. "
    assert not qa.dongude_mi("Giriş. " + cumle + " ".join(f"{n}. madde {n * 7} mm" for n in range(60)))
    assert qa.dongude_mi("Giriş. " + cumle * 5)


@pytest.mark.parametrize("cevap,yok", [
    ("BULUNAMADI", True), ("**BULUNAMADI**", True),
    ("BELGELER içinde GPS modülünün modeli bulunmamaktadır.", True),
    ("Belgelerde 600 m yazıyor", False), ("600 metre", False),
])
def test_bulunamadi_bicimleri(cevap, yok):
    assert bool(qa._YOK.match(cevap)) == yok


def test_bulunamadi_demeden_once_ikinci_kez_bakar(ortam, monkeypatch):
    depo, dizin, yaz = ortam
    yaz("a.cs", "telemetri = v[0];")
    dizin.tara()
    monkeypatch.setattr("laai.config.EN_AZ_BENZERLIK", 0)
    cagri = []

    def sahte(mesajlar, dusun=False, en_cok=0, sicaklik=0):
        cagri.append(dusun)
        yield "metin", ["BULUNAMADI", "terim", "İNCELEME: K1 parçasında.\nCEVAP: Sıcaklık\nKAYNAK: K1 1", "SONUÇ: UYGUN"][len(cagri) - 1]
        yield "bitti", {}
    monkeypatch.setattr("laai.ollama.sohbet", sahte)
    olaylar = list(qa.cevapla(depo, "telemetri sırası"))
    assert cagri == [False] * 4  # ilk deneme, terimler, ikinci deneme, uygunluk denetimi
    assert [o["cevap"] for o in olaylar if o["tur"] == "son"] == ["Sıcaklık"]
    assert not any("KAYNAK" in o["metin"] for o in olaylar if o["tur"] == "metin")


def test_dongudeki_dusunme_kesilir(ortam, monkeypatch):
    depo, dizin, yaz = ortam
    yaz("a.cs", "telemetri = v[0];")
    dizin.tara()
    monkeypatch.setattr("laai.config.EN_AZ_BENZERLIK", 0)

    def sahte(mesajlar, dusun=False, en_cok=0, sicaklik=0):
        while dusun:
            yield "dusunce", "hmm " * 50
        yield "metin", "İNCELEME: K1.\nCEVAP: Nem\nKAYNAK: K1 1"
        yield "bitti", {}
    monkeypatch.setattr("laai.ollama.sohbet", sahte)
    son = list(qa.cevapla(depo, "telemetri sırası", derin=True))[-1]
    assert son["cevap"] == "Nem" and son["bulundu"]


def test_genis_kaynak_araligi_ilgili_satirlara_iner():
    kod = {n: f"panel{n}.Width = {n};" for n in range(1, 301)}
    for n, ad in enumerate(["Sicaklik", "Nem", "Basinc", "Irtifa", "Enlem"]):
        kod[200 + n] = f"lbl{ad}.Text = v[{n}];"
    b = qa.Blok(1, "a/X.cs", "kod", "satir", 1, 300, "", "", kod)
    _, k = qa.kaynaklari_coz("1. Sıcaklık\n2. Nem\n3. Basınç\n4. İrtifa\n5. Enlem\nKAYNAK: K1", [b])
    assert (k[0]["bas"], k[0]["son"]) == (200, 204)


def test_dongude_yeniden_dener(ortam, monkeypatch):
    depo, dizin, yaz = ortam
    yaz("a.cs", "telemetri = v[0];")
    dizin.tara()
    monkeypatch.setattr("laai.config.EN_AZ_BENZERLIK", 0)

    def sahte(mesajlar, dusun=False, en_cok=0, sicaklik=0):
        if "SONUÇ: UYGUN" in mesajlar[-1]["content"]:
            yield "metin", "SONUÇ: UYGUN"
            return
        while not sicaklik:
            yield "metin", "CEVAP: Bu değer belgelerde iki ayrı yerde geçiyor ve hangisinin sorulduğu belli değil, o yüzden tartışıyorum. "
        yield "metin", "İNCELEME: K1.\nCEVAP: Nem\nKAYNAK: K1 1"
        yield "bitti", {}
    monkeypatch.setattr("laai.ollama.sohbet", sahte)
    olaylar = list(qa.cevapla(depo, "telemetri sırası"))
    assert "sil" in [o["tur"] for o in olaylar]
    assert [o["cevap"] for o in olaylar if o["tur"] == "son"] == ["Nem"]


def test_uydurma_sayi_yakalanir():
    baglam = "irtifa 3127.4 m, baud 9600, tarih 12.06.2026"
    assert qa.dogrulanmayan_sayilar("Apogee 3127,4 m, yaklaşık 3127 m, baud 9600", baglam) == []
    assert qa.dogrulanmayan_sayilar("Apogee 3500 m", baglam) == ["3500"]


def test_bloklar_bitisik_kodu_birlestirir(ortam):
    depo, dizin, yaz = ortam
    yaz("u.cs", "\n".join(f"satir{i};" for i in range(1, 200)))
    dizin.tara()
    blk = qa.bloklar(depo, depo.ara(np.ones(256), "satir61"), 16000)
    assert len(blk) == 1 and blk[0].satirlar[61] == "satir61;" and "61| satir61;" in blk[0].istem()


def test_sunucu_disari_kapali(tmp_path, monkeypatch):
    from fastapi import HTTPException
    from fastapi.testclient import TestClient
    from laai import config, server
    monkeypatch.setattr(config, "BELGELER", tmp_path / "b")
    monkeypatch.setattr(config, "VERI", tmp_path / "v")
    monkeypatch.setattr(config, "VERITABANI", tmp_path / "v" / "t.db")
    (tmp_path / "gizli.txt").write_text("x")
    c = TestClient(server.uygulama(), base_url="http://127.0.0.1:8760")
    assert c.get("/api/durum").status_code == 200
    assert c.get("/api/durum", headers={"host": "kotu.example"}).status_code == 403
    assert c.get("/api/durum", headers={"origin": "http://kotu.example"}).status_code == 403
    assert c.get("/api/goster", params={"yol": "../gizli.txt", "yer": "satir", "bas": 1, "son": 1}).status_code == 400
    with pytest.raises(HTTPException):
        server.guvenli_yol("C:/Windows/win.ini")
    r = c.post("/api/yukle", data={"klasor": "raporlar"},
               files=[("dosyalar", ("çıktı.txt", b"a")), ("dosyalar", ("a.exe", b"a"))])
    assert r.json() == {"yuklenen": ["raporlar/çıktı.txt"], "atlanan": ["raporlar/a.exe"]}
    r = c.post("/api/yukle", files=[("dosyalar", ("../../disari.txt", b"a"))])
    assert not (tmp_path.parent / "disari.txt").exists() and not (tmp_path / "disari.txt").exists()
    assert c.delete("/api/dosya", params={"yol": "raporlar/çıktı.txt"}).status_code == 200
    assert not (tmp_path / "b/raporlar/çıktı.txt").exists()
    assert len(list((tmp_path / "v/silinenler").iterdir())) == 1
