"""Dosyaları, kaynağı gösterilebilen parçalara çevirir."""
from __future__ import annotations

import csv
import gzip
import io
import re
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from . import config


@dataclass
class Parca:
    metin: str
    tur: str          # metin | kod | tablo | gorsel | ork
    yer: str          # sayfa | satir | slayt | bolum | hucre | resim
    bas: int = 0
    son: int = 0
    baslik: str = ""


@dataclass
class GorselIs:
    """Modelin gözle okuması gereken sayfa ya da resim."""
    no: int
    yer: str
    baslik: str = ""
    tam: bool = False  # True: sayfada metin yok, her şeyi yazıya dök


@dataclass
class Okunan:
    parcalar: list[Parca] = field(default_factory=list)
    gorseller: list[GorselIs] = field(default_factory=list)
    uyari: str = ""


def oku(yol: Path) -> Okunan:
    uz = yol.suffix.lower()
    if uz == ".pdf":
        return _pdf(yol)
    if uz == ".docx":
        return _docx(yol)
    if uz == ".pptx":
        return _pptx(yol)
    if uz in (".xlsx", ".xlsm"):
        return _xlsx(yol)
    if uz == ".ork":
        return _ork(yol)
    if uz in config.TABLO:
        return _csv(yol)
    if uz in config.GORSEL:
        return Okunan(gorseller=[GorselIs(1, "resim", yol.stem, tam=True)])
    if uz in config.KOD:
        return Okunan(parcalar=kod_bol(metin_ac(yol)))
    if uz in config.METIN:
        return Okunan(parcalar=satir_bol(metin_ac(yol)))
    raise ValueError(f"{uz or 'uzantısız'} dosyalar desteklenmiyor")


# ---------------------------------------------------------------- düz metin ve kod

def metin_ac(yol: Path) -> str:
    ham = yol.read_bytes()
    if ham[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return ham.decode("utf-16")
    try:
        return ham.decode("utf-8-sig")
    except UnicodeDecodeError:
        return ham.decode("cp1254", errors="replace")


_SEMBOL = re.compile(
    r"^\s*(?:"
    r"(?:(?:public|private|protected|internal|static|sealed|abstract|partial|export)\s+)*"
    r"(?:class|struct|enum|interface|namespace|def|function)\s+(?P<a>\w+)"
    r"|(?!(?:return|else|new|throw|if|while|for|switch|case)\b)"
    r"[\w:<>\[\],*&~]+(?:\s+[\w:<>\[\],*&~]+)*\s+[*&]?(?P<b>[\w:~]+)\s*\([^;]*$"
    r")"
)


def _sembol(satir: str) -> str | None:
    m = _SEMBOL.match(satir)
    return (m.group("a") or m.group("b")) if m else None


def kod_bol(metin: str, en_cok_satir: int = 60, en_cok_kar: int = 3200, ortusme: int = 6) -> list[Parca]:
    satirlar = metin.splitlines()
    parcalar: list[Parca] = []
    i, n = 0, len(satirlar)
    son_sembol = ""
    while i < n:
        j, kar = i, 0
        while j < n and j - i < en_cok_satir and (kar + len(satirlar[j]) <= en_cok_kar or j == i):
            kar += len(satirlar[j]) + 1
            j += 1
        if j < n:  # mümkünse boş satırda, yani fonksiyon arasında böl
            for k in range(j, max(i + 15, j - 25), -1):
                if not satirlar[k - 1].strip():
                    j = k
                    break
        govde = satirlar[i:j]
        semboller = [s for s in map(_sembol, govde) if s]
        if any(s.strip() for s in govde):
            adlar = list(dict.fromkeys(([son_sembol] if son_sembol else []) + semboller))
            parcalar.append(Parca("\n".join(s[:1500] for s in govde), "kod", "satir", i + 1, j, ", ".join(adlar[:8])))
        if semboller:
            son_sembol = semboller[-1]
        if j >= n:
            break
        i = max(j - ortusme, i + 1)
    return parcalar


def satir_bol(metin: str, en_cok_kar: int = 1400) -> list[Parca]:
    satirlar = metin.splitlines()
    parcalar, i, baslik = [], 0, ""
    while i < len(satirlar):
        j, kar = i, 0
        while j < len(satirlar) and (kar + len(satirlar[j]) <= en_cok_kar or j == i):
            if j > i and satirlar[j].startswith("#") and kar > 300:
                break
            kar += len(satirlar[j]) + 1
            j += 1
        for s in satirlar[i:j]:
            if s.startswith("#"):
                baslik = s.strip("# ").strip()
                break
        govde = "\n".join(satirlar[i:j])
        if govde.strip():
            parcalar.append(Parca(govde, "metin", "satir", i + 1, j, baslik))
        i = j
    return parcalar


def paragraf_bol(metin: str, en_cok: int = 1400, ortusme: int = 200) -> list[str]:
    """Sayfa metnini satır sınırlarında, az örtüşmeyle böler."""
    metin = re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]{3,}", "   ", metin)).strip()
    if len(metin) <= en_cok:
        return [metin] if metin else []
    cikti, bas = [], 0
    while bas < len(metin):
        son = min(bas + en_cok, len(metin))
        if son < len(metin):
            kes = metin.rfind("\n", bas + en_cok // 2, son)
            if kes < 0:
                kes = metin.rfind(" ", bas + en_cok // 2, son)
            if kes > 0:
                son = kes
        cikti.append(metin[bas:son].strip())
        if son >= len(metin):
            break
        geri = metin.find("\n", son - ortusme, son)
        bas = geri + 1 if geri >= 0 else son
    return [c for c in cikti if c]


# ---------------------------------------------------------------- PDF

def _pdf(yol: Path) -> Okunan:
    import pymupdf

    c = Okunan()
    with pymupdf.open(yol) as d:
        if d.needs_pass:
            raise ValueError("PDF parolalı, okunamadı")
        sayfa_resim = []
        gecis: Counter = Counter()
        for s in d:
            alan = abs(s.rect.width * s.rect.height) or 1
            resimler = []
            for r in s.get_image_info(hashes=True):
                x0, y0, x1, y1 = r["bbox"]
                resimler.append((r["digest"], max(0, x1 - x0) * max(0, y1 - y0) / alan))
            for dig in {r[0] for r in resimler}:
                gecis[dig] += 1
            sayfa_resim.append(resimler)
        for i, s in enumerate(d):
            metin = s.get_text("text", sort=True).strip()
            for p in paragraf_bol(metin):
                c.parcalar.append(Parca(p, "metin", "sayfa", i + 1, i + 1))
            # Üst bilgi logoları her sayfada tekrarlanır; onları görsel sayma.
            onemli = any(a >= 0.05 and gecis[g] <= 3 for g, a in sayfa_resim[i])
            az_metin = len(metin) < 60
            if az_metin and (sayfa_resim[i] or s.get_drawings()):
                c.gorseller.append(GorselIs(i + 1, "sayfa", tam=True))
            elif onemli or _cizim_var(s):
                c.gorseller.append(GorselIs(i + 1, "sayfa"))
    return c


def _cizim_var(sayfa) -> bool:
    """Tablo çizgileri dışında, grafik ya da şema gibi eğri/eğik çizim var mı?"""
    egri = 0
    for cizim in sayfa.get_drawings():
        for oge in cizim["items"]:
            if oge[0] == "c":
                egri += 1
            elif oge[0] == "l" and abs(oge[1].x - oge[2].x) > 1 and abs(oge[1].y - oge[2].y) > 1:
                egri += 1
            if egri > 40:
                return True
    return False


# ---------------------------------------------------------------- Word, PowerPoint, Excel

def _docx(yol: Path) -> Okunan:
    import docx
    from docx.table import Table

    d = docx.Document(str(yol))
    c = Okunan()
    baslik, tampon, sira = "", [], 0

    def bosalt():
        for p in paragraf_bol("\n".join(tampon)):
            c.parcalar.append(Parca(p, "metin", "bolum", sira, sira, baslik))
        tampon.clear()

    for oge in d.iter_inner_content():
        if isinstance(oge, Table):
            for satir in oge.rows:
                hucreler = list(dict.fromkeys(h.text.strip().replace("\n", " ") for h in satir.cells))
                tampon.append(" | ".join(hucreler))
            continue
        stil = (oge.style.name or "").lower() if oge.style else ""
        if stil.startswith(("heading", "başlık", "title")) and oge.text.strip():
            bosalt()
            sira += 1
            baslik = oge.text.strip()
        if oge.text.strip():
            tampon.append(oge.text.strip())
    bosalt()
    for i, _ in enumerate(_docx_resimler(yol), 1):
        c.gorseller.append(GorselIs(i, "resim"))
    return c


def _docx_resimler(yol: Path) -> list[bytes]:
    with zipfile.ZipFile(yol) as z:
        adlar = sorted(
            (a for a in z.namelist() if a.startswith("word/media/") and Path(a).suffix.lower() in config.GORSEL),
            key=lambda a: [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", a)],
        )
        return [z.read(a) for a in adlar if z.getinfo(a).file_size > 8000]


def _pptx_resimler(yol: Path) -> list[tuple[int, bytes]]:
    from pptx import Presentation

    cikti = []
    for i, slayt in enumerate(Presentation(str(yol)).slides, 1):
        for sekil in slayt.shapes:
            try:
                veri = sekil.image.blob
            except (AttributeError, ValueError):
                continue
            if len(veri) > 8000:
                cikti.append((i, veri))
    return cikti


def _pptx(yol: Path) -> Okunan:
    from pptx import Presentation

    c = Okunan()
    for i, slayt in enumerate(Presentation(str(yol)).slides, 1):
        satirlar = []
        for sekil in slayt.shapes:
            if sekil.has_text_frame:
                satirlar.append(sekil.text_frame.text)
            if getattr(sekil, "has_table", False) and sekil.has_table:
                satirlar += [" | ".join(h.text for h in r.cells) for r in sekil.table.rows]
        if slayt.has_notes_slide:
            satirlar.append("Notlar: " + slayt.notes_slide.notes_text_frame.text)
        for p in paragraf_bol("\n".join(satirlar)):
            c.parcalar.append(Parca(p, "metin", "slayt", i, i))
    for no, (slayt_no, _) in enumerate(_pptx_resimler(yol), 1):
        c.gorseller.append(GorselIs(no, "resim", f"{slayt_no}. slayttaki görsel"))
    return c


def _xlsx(yol: Path) -> Okunan:
    import openpyxl

    c = Okunan()
    kitap = openpyxl.load_workbook(yol, data_only=True, read_only=True)
    try:
        for sayfa in kitap.worksheets:
            satirlar = []
            for no, r in enumerate(sayfa.iter_rows(values_only=True), 1):
                degerler = ["" if v is None else str(v) for v in r]
                if any(degerler):
                    satirlar.append((no, " | ".join(degerler).rstrip(" |")))
            _tablo_ekle(c, satirlar, "hucre", sayfa.title)
    finally:
        kitap.close()
    return c


# ---------------------------------------------------------------- CSV

def _csv(yol: Path) -> Okunan:
    metin = metin_ac(yol)
    c = Okunan()
    _tablo_ekle(c, [(i, s) for i, s in enumerate(metin.splitlines(), 1) if s.strip()], "satir", "")
    ozet = _sayisal_ozet(metin)
    if ozet:
        c.parcalar.insert(0, Parca(ozet, "tablo", "bolum", 0, 0, "Sütun istatistikleri (tüm satırlardan hesaplandı)"))
    return c


def _tablo_ekle(c: Okunan, satirlar: list[tuple[int, str]], yer: str, ad: str, sinir: int = 600) -> None:
    if not satirlar:
        return
    ust = next((s for _, s in satirlar if not s.startswith("#")), satirlar[0][1])[:500]
    baslik = f"{ad} | Sütunlar: {ust}" if ad else f"Sütunlar: {ust}"
    if len(satirlar) > sinir:
        adim = len(satirlar) // 300 + 1
        ornek = [s for i, s in enumerate(satirlar) if i < 60 or i % adim == 0 or s[1].startswith("#")]
        c.uyari = f"Büyük tablo: {len(satirlar)} satırın {len(ornek)} tanesi örnek olarak okundu, istatistikler tümünden"
        satirlar = ornek
    grup: list[tuple[int, str]] = []
    kar = 0
    for no, s in satirlar + [(None, "")]:
        if no is None or kar + len(s) > 1500:
            if grup:
                # Satır numarası atlamalı olabilir, bu yüzden her satıra kendi numarası yazılır.
                govde = "\n".join(f"{n}| {t}" for n, t in grup)
                c.parcalar.append(Parca(govde, "tablo", yer, grup[0][0], grup[-1][0], baslik))
            grup, kar = [], 0
        if no is not None:
            grup.append((no, s[:1500]))
            kar += len(s)


def _sayisal_ozet(metin: str) -> str:
    satirlar = metin.splitlines()
    # OpenRocket CSV çıktısında sütun adları "# Time (s),Altitude (m),..." diye yorum satırındadır.
    olaylar = [s.lstrip("# ") for s in satirlar if s.startswith("# Event")]
    yorumlar = [s.lstrip("# ") for s in satirlar if s.startswith("#") and not s.startswith("# Event")]
    veri = [s for s in satirlar if s.strip() and not s.startswith("#")]
    if len(veri) < 3:
        return ""
    ayrac = max(",;\t", key=veri[len(veri) // 2].count)
    tablo = list(csv.reader(io.StringIO("\n".join(veri)), delimiter=ayrac))

    def say(x: str) -> float | None:
        x = x.strip()
        if ayrac != ",":
            x = x.replace(",", ".")
        try:
            v = float(x)
            return v if v == v and abs(v) != float("inf") else None
        except ValueError:
            return None

    if all(say(h) is None for h in tablo[0]):
        adlar, tablo = tablo[0], tablo[1:]
    else:
        aday = [next(csv.reader([y], delimiter=ayrac)) for y in yorumlar if ayrac in y]
        adlar = next((a for a in aday if len(a) == len(tablo[0])), [f"Sütun {i+1}" for i in range(len(tablo[0]))])
    cikti = [f"{len(tablo)} veri satırı."]
    zaman = next((i for i, a in enumerate(adlar) if re.search(r"time|zaman|süre", a, re.I)), None)
    for i, ad in enumerate(adlar):
        ciftler = [(say(r[i]), r) for r in tablo if i < len(r)]
        ciftler = [(v, r) for v, r in ciftler if v is not None]
        if not ciftler:
            continue
        kucuk, buyuk = min(ciftler, key=lambda t: t[0]), max(ciftler, key=lambda t: t[0])
        ne_zaman = lambda r: f" (zaman={r[zaman].strip()})" if zaman is not None and zaman != i and zaman < len(r) else ""
        cikti.append(
            f"{ad.strip()}: en küçük {kucuk[0]:g}{ne_zaman(kucuk[1])}, en büyük {buyuk[0]:g}{ne_zaman(buyuk[1])}, "
            f"ilk {ciftler[0][0]:g}, son {ciftler[-1][0]:g}"
        )
    return "\n".join(cikti + olaylar[:60])


# ---------------------------------------------------------------- OpenRocket

_BILESEN = {
    "stage": "Kademe", "nosecone": "Burun konisi", "bodytube": "Gövde borusu", "transition": "Geçiş parçası",
    "trapezoidfinset": "Trapez kanatçık seti", "ellipticalfinset": "Eliptik kanatçık seti",
    "freeformfinset": "Serbest biçimli kanatçık seti", "tubefinset": "Tüp kanatçık seti",
    "innertube": "İç tüp / motor yatağı", "tubecoupler": "Bağlantı tüpü (coupler)", "engineblock": "Motor bloğu",
    "centeringring": "Merkezleme halkası", "bulkhead": "Bölme (bulkhead)", "launchlug": "Kılavuz kızağı",
    "railbutton": "Ray butonu", "parachute": "Paraşüt", "streamer": "Şerit (streamer)", "shockcord": "Şok kordonu",
    "masscomponent": "Kütle bileşeni", "parallelstage": "Yan kademe (booster)", "podset": "Pod seti",
}
_OZELLIK = {
    "length": "Uzunluk", "thickness": "Et kalınlığı", "radius": "Yarıçap", "aftradius": "Arka yarıçap",
    "foreradius": "Ön yarıçap", "outerradius": "Dış yarıçap", "innerradius": "İç yarıçap", "shape": "Biçim",
    "material": "Malzeme", "finish": "Yüzey", "fincount": "Kanatçık sayısı", "rootchord": "Kök veter",
    "tipchord": "Uç veter", "sweeplength": "Ok uzunluğu", "height": "Yükseklik", "crosssection": "Kesit",
    "cant": "Kanatçık açısı", "diameter": "Çap", "cd": "Sürükleme katsayısı (CD)", "mass": "Kütle",
    "overridemass": "Elle girilen kütle", "overridecg": "Elle girilen ağırlık merkezi", "linecount": "İp sayısı",
    "linelength": "İp uzunluğu", "deployevent": "Açılma olayı", "deployaltitude": "Açılma irtifası",
    "deploydelay": "Açılma gecikmesi", "position": "Konum", "axialoffset": "Eksenel konum", "comment": "Not",
    "packedlength": "Paket uzunluğu", "packedradius": "Paket yarıçapı", "masscomponenttype": "Kütle türü",
    "aftshoulderlength": "Arka omuz uzunluğu", "aftshoulderradius": "Arka omuz yarıçapı",
    "launchrodlength": "Rampa uzunluğu", "launchrodangle": "Rampa açısı", "windaverage": "Ortalama rüzgâr",
    "launchaltitude": "Rampa rakımı", "launchlatitude": "Enlem", "launchlongitude": "Boylam",
    "windturbulence": "Rüzgâr türbülansı", "winddirection": "Rüzgâr yönü", "launchroddirection": "Rampa yönü",
}
_UZUNLUK = {
    "length", "thickness", "radius", "aftradius", "foreradius", "outerradius", "innerradius", "rootchord", "tipchord",
    "sweeplength", "height", "diameter", "linelength", "deployaltitude", "position", "axialoffset", "packedlength",
    "packedradius", "aftshoulderlength", "aftshoulderradius", "overridecg", "launchrodlength", "launchaltitude",
}
_UCUS = {
    "maxaltitude": ("En yüksek irtifa (apogee)", "m"), "maxvelocity": ("En yüksek hız", "m/s"),
    "maxacceleration": ("En yüksek ivme", "m/s²"), "maxmach": ("En yüksek Mach", ""),
    "timetoapogee": ("Apogee'ye ulaşma süresi", "s"), "flighttime": ("Toplam uçuş süresi", "s"),
    "groundhitvelocity": ("Yere çarpma hızı", "m/s"), "launchrodvelocity": ("Rampadan çıkış hızı", "m/s"),
    "deploymentvelocity": ("Paraşüt açılma anındaki hız", "m/s"), "optimumdelay": ("En uygun gecikme", "s"),
}
_ATLA = {"id", "color", "linestyle", "appearance", "insideappearance", "preset", "configid", "finpoints"}


def ork_xml(yol: Path) -> ET.Element:
    ham = yol.read_bytes()
    if ham[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(ham)) as z:
            ad = next((a for a in z.namelist() if a.lower().endswith(".ork")), None)
            if ad is None:
                raise ValueError(".ork arşivinde roket tanımı yok")
            ham = z.read(ad)
    elif ham[:2] == b"\x1f\x8b":
        ham = gzip.decompress(ham)
    return ET.fromstring(ham)


def _deger(etiket: str, el: ET.Element) -> str:
    v = (el.text or "").strip()
    if etiket in _UZUNLUK:
        m = re.fullmatch(r"(auto )?(-?[\d.]+(?:[eE]-?\d+)?)", v)
        if m:
            x = float(m.group(2))
            v = f"{x:g} m" + (f" ({x * 1000:g} mm)" if abs(x) < 10 else "") + (" [otomatik]" if m.group(1) else "")
    elif etiket in ("mass", "overridemass") and v:
        v = f"{v} kg"
    elif etiket == "material":
        v += f" (yoğunluk {el.get('density')}, tür {el.get('type')})"
    if etiket in ("position", "axialoffset") and (el.get("type") or el.get("method")):
        v += f" ({el.get('type') or el.get('method')} noktasından)"
    return v


def _ork(yol: Path) -> Okunan:
    kok = ork_xml(yol)
    roket = kok.find("rocket")
    if roket is None:
        raise ValueError(".ork dosyasında roket tanımı yok")
    c = Okunan()
    ad = (roket.findtext("name") or "Roket").strip()
    genel = [f"Roket adı: {ad}"]
    for k, t in (("designer", "Tasarımcı"), ("revision", "Sürüm"), ("comment", "Not")):
        if (roket.findtext(k) or "").strip():
            genel.append(f"{t}: {roket.findtext(k).strip()}")

    bilesenler: list[str] = []
    motorlar: list[str] = []
    agac: list[str] = []

    def gez(el: ET.Element, yol_adi: str, derin: int) -> None:
        alt = el.find("subcomponents")
        for b in (alt if alt is not None else []):
            tur = _BILESEN.get(b.tag, b.tag)
            isim = (b.findtext("name") or tur).strip()
            tam = f"{yol_adi} > {isim}"
            satir = [f"[{tur}] {tam}"]
            for o in b:
                if o.tag in _ATLA or o.tag in ("subcomponents", "name") or len(o):
                    continue
                if o.tag == "position" and b.find("axialoffset") is not None:
                    continue
                v = _deger(o.tag, o)
                if v:
                    satir.append(f"  {_OZELLIK.get(o.tag, o.tag)}: {v}")
            for m in b.iter("motor") if b.find("motormount") is not None else []:
                bilgi = ", ".join(f"{k}={(m.findtext(k) or '').strip()}" for k in
                                  ("type", "manufacturer", "designation", "diameter", "length", "delay") if m.findtext(k))
                motorlar.append(f"Motor ({isim}): {bilgi} [çap ve uzunluk metre]")
            bilesenler.append("\n".join(satir))
            agac.append("  " * derin + f"- {isim} ({tur})")
            gez(b, tam, derin + 1)

    gez(roket, ad, 0)
    genel += list(dict.fromkeys(motorlar)) + ["Bileşen ağacı:"] + agac
    for p in paragraf_bol("\n".join(genel), 2500):
        c.parcalar.append(Parca(p, "ork", "bolum", 1, 1, "Roket genel bilgileri, motor ve bileşen ağacı"))
    tampon = ""
    for b in bilesenler + [None]:
        if b is None or len(tampon) + len(b) > 1500:
            if tampon:
                c.parcalar.append(Parca(tampon.strip(), "ork", "bolum", 2, 2, "Bileşen ölçüleri ve malzemeleri"))
            tampon = ""
        if b is not None:
            tampon += b + "\n"

    sim_sayisi = 0
    for i, sim in enumerate(kok.iterfind("simulations/simulation"), 1):
        isim = (sim.findtext("name") or f"Simülasyon {i}").strip()
        metin = [f"OpenRocket simülasyonu: {isim} (durum: {sim.get('status', '?')})"]
        kosul = sim.find("conditions")
        for o in (kosul if kosul is not None else []):
            if len(o) == 0 and (o.text or "").strip() and o.tag not in _ATLA:
                metin.append(f"{_OZELLIK.get(o.tag, o.tag)}: {_deger(o.tag, o)}")
        ucus = sim.find("flightdata")
        if ucus is None:
            metin.append("Bu simülasyon çalıştırılmamış, sonuç verisi yok.")
            c.parcalar.append(Parca("\n".join(metin), "ork", "bolum", 10 + i, 10 + i, f"Simülasyon: {isim}"))
            continue
        sim_sayisi += 1
        for k, (t, birim) in _UCUS.items():
            if ucus.get(k):
                metin.append(f"{t}: {ucus.get(k)} {birim}".strip())
        metin += [f"Uyarı: {(u.text or '').strip()}" for u in ucus.iterfind("warning") if (u.text or "").strip()]
        c.parcalar.append(Parca("\n".join(metin), "ork", "bolum", 10 + i, 10 + i, f"Simülasyon: {isim} - sonuçlar"))
        for dal in ucus.iterfind("databranch"):
            for p in paragraf_bol(_dal_ozeti(dal), 2800):
                c.parcalar.append(Parca(p, "ork", "bolum", 10 + i, 10 + i, f"Simülasyon: {isim} - uçuş verisi"))
    if not sim_sayisi:
        c.uyari = "Dosyada çalıştırılmış simülasyon yok; irtifa ve hız gibi sonuçlar bulunamaz"
    return c


def _dal_ozeti(dal: ET.Element) -> str:
    adlar = next(csv.reader([dal.get("types", "")]))
    veri = []
    for n in dal.iterfind("datapoint"):
        satir = []
        for x in (n.text or "").split(","):
            try:
                satir.append(float(x))
            except ValueError:
                satir.append(float("nan"))
        if len(satir) == len(adlar):
            veri.append(satir)
    cikti = [f"Uçuş dalı: {dal.get('name', '')}. Birimler SI (m, m/s, m/s², N, kg, s)."]
    if not veri:
        return cikti[0]
    zaman = next((i for i, a in enumerate(adlar) if a.strip().lower() == "time"), 0)
    for e in dal.iterfind("event"):
        try:
            t = float(e.get("time", "nan"))
        except ValueError:
            continue
        en_yakin = min(veri, key=lambda r: abs(r[zaman] - t))
        secili = [f"{a.strip()}={v:.4g}" for a, v in zip(adlar, en_yakin)
                  if v == v and re.search(r"altitude|total velocity|total acceleration|stability|mach|thrust", a, re.I)]
        cikti.append(f"Olay {e.get('type')} t={t:.2f} s: " + ", ".join(secili[:8]))
    for i, a in enumerate(adlar):
        dolu = [r for r in veri if r[i] == r[i] and abs(r[i]) != float("inf")]
        if not dolu:
            continue
        k, b = min(dolu, key=lambda r: r[i]), max(dolu, key=lambda r: r[i])
        cikti.append(f"{a.strip()}: en küçük {k[i]:.4g} (t={k[zaman]:.2f}), en büyük {b[i]:.4g} (t={b[zaman]:.2f})")
    return "\n".join(cikti)


# ---------------------------------------------------------------- görüntüler

def gorsel_al(yol: Path, no: int, en_cok: int = 1440) -> bytes:
    """Sayfa ya da resmi, modele ve arayüze verilecek JPEG olarak döndürür."""
    from PIL import Image

    uz = yol.suffix.lower()
    if uz == ".pdf":
        import pymupdf

        with pymupdf.open(yol) as d:
            s = d[no - 1]
            olcek = min(en_cok / max(s.rect.width, s.rect.height), 3.0)
            ham = s.get_pixmap(matrix=pymupdf.Matrix(olcek, olcek)).tobytes("png")
    elif uz == ".docx":
        ham = _docx_resimler(yol)[no - 1]
    elif uz == ".pptx":
        ham = _pptx_resimler(yol)[no - 1][1]
    else:
        ham = yol.read_bytes()
    return kucult(ham, en_cok)


def kucult(ham: bytes, en_cok: int = 1440) -> bytes:
    from PIL import Image, ImageOps

    r = ImageOps.exif_transpose(Image.open(io.BytesIO(ham)))
    if r.mode in ("RGBA", "LA", "P"):
        r = r.convert("RGBA")
        zemin = Image.new("RGBA", r.size, "white")
        r = Image.alpha_composite(zemin, r)
    r = r.convert("RGB")
    r.thumbnail((en_cok, en_cok))
    b = io.BytesIO()
    r.save(b, "JPEG", quality=88)
    return b.getvalue()
