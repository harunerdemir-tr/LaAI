"""belgeler/ klasörünü izler, değişenleri okur, boş zamanda görselleri ve kodları modele okutur."""
from __future__ import annotations

import logging
import os
import threading
import time
from pathlib import Path

from . import config, ollama, readers
from .readers import Parca
from .store import Depo

log = logging.getLogger("laai")

_OZET_YOK = {".json", ".xml", ".css", ".html", ".ui", ".xaml", ".yaml", ".yml", ".toml", ".cfg", ".ini"}

_GORSEL_ISTEMI = (
    "Bu görsel bir roket takımının '{yol}' belgesinden. {gorev}\n"
    "Kurallar: Türkçe yaz. Görünen her yazıyı, sayıyı, birimi, eksen adını, etiketi ve tablo hücresini aynen aktar. "
    "Şema ya da akış varsa kutuları ve aralarındaki bağlantıları sırayla yaz. Grafikse eksenleri ve okunabilen "
    "değerleri yaz. Okuyamadığın yeri [okunamadı] diye belirt. Tahmin ve yorum ekleme."
)
_OZET_ISTEMI = (
    "Aşağıdaki kod bir roket takımının '{yol}' dosyasından, {bas}-{son}. satırlar.\n\n{kod}\n\n"
    "Bu parçanın ne yaptığını arama dizini için Türkçe, en fazla 2 kısa cümleyle yaz. Somut ol: işlenen verileri, "
    "donanımı, sabitleri ve değerlerini koddaki sırasıyla adlandır. Parçada bulunmayan hiçbir şeyden söz etme; "
    "'yoktur', 'yer almaz' gibi cümleler kurma. Dosyanın genel amacını tahmin etme."
)


class SoruOnce(Exception):
    """Kullanıcı soru sordu, arka plan işi bırakıldı."""


class Dizinleyici:
    def __init__(self, depo: Depo, kok: Path = config.BELGELER):
        self.depo, self.kok = depo, kok
        self._soru = 0
        self._soru_kilit = threading.Lock()
        self._dur = threading.Event()
        self._uyan = threading.Event()
        self.su_an = ""

    # ---- soru önceliği
    def __enter__(self):
        with self._soru_kilit:
            self._soru += 1

    def __exit__(self, *_):
        with self._soru_kilit:
            self._soru -= 1

    def uyandir(self) -> None:
        self._uyan.set()

    def baslat(self) -> None:
        threading.Thread(target=self._dongu, daemon=True, name="dizinleyici").start()

    def durdur(self) -> None:
        self._dur.set()
        self._uyan.set()

    def _dongu(self) -> None:
        while not self._dur.is_set():
            try:
                self.tara()
                if not self._soru and self.is_yap():
                    continue
            except Exception:
                log.exception("Dizinleme hatası")
            self.su_an = ""
            self._uyan.wait(3)
            self._uyan.clear()

    # ---- 1. aşama: dosyaları oku
    def _disk(self) -> dict[str, os.stat_result]:
        bulunan = {}
        for kok, klasorler, adlar in os.walk(self.kok):
            klasorler[:] = [k for k in klasorler if k.lower() not in config.ATLANAN_KLASORLER]
            for ad in adlar:
                if ad.startswith(("~$", ".")) or ad.lower() in ("thumbs.db", "desktop.ini"):
                    continue
                p = Path(kok) / ad
                try:
                    bulunan[p.relative_to(self.kok).as_posix()] = p.stat()
                except OSError:
                    pass
        return bulunan

    def tara(self) -> None:
        disk = self._disk()
        kayitli = {d["yol"]: d for d in self.depo.dosyalar()}
        for yol in kayitli.keys() - disk.keys():
            self.depo.dosya_sil(yol)
        yeni = []
        for yol, st in sorted(disk.items()):
            k = kayitli.get(yol)
            if k and k["boyut"] == st.st_size and k["mtime"] == st.st_mtime and k["durum"] != "bekliyor":
                continue
            if time.time() - st.st_mtime < 0.5:  # hâlâ yazılıyor olabilir, sonraki turda bak
                continue
            self.depo.dosya_yaz(yol, st.st_size, st.st_mtime, "bekliyor")
            yeni.append((yol, st))
        for yol, st in yeni:
            if self._dur.is_set():
                return
            self._oku(yol, st)

    def _oku(self, yol: str, st: os.stat_result) -> None:
        self.su_an = f"{yol} okunuyor"
        tam = self.kok / yol
        dosya_id = self.depo.dosya_yaz(yol, st.st_size, st.st_mtime, "bekliyor")
        self.depo.icerik_sil(dosya_id)  # eski sürümün bilgisi cevaplara karışmasın
        uz = tam.suffix.lower()
        if uz not in config.DESTEKLENEN:
            self.depo.dosya_yaz(yol, st.st_size, st.st_mtime, "desteklenmiyor", f"{uz or 'Uzantısız'} dosyaları okunamıyor")
            return
        if st.st_size > config.EN_BUYUK_DOSYA:
            self.depo.dosya_yaz(yol, st.st_size, st.st_mtime, "hata", "Dosya 200 MB'tan büyük")
            return
        try:
            o = readers.oku(tam)
        except PermissionError:
            return  # başka program yazıyor; "bekliyor" kaldığı için yeniden denenecek
        except Exception as e:
            log.warning("%s okunamadı: %s", yol, e)
            self.depo.dosya_yaz(yol, st.st_size, st.st_mtime, "hata", f"Okunamadı: {e}")
            return
        parcalar = o.parcalar
        idler = []
        for i in range(0, len(parcalar), 16):
            grup = parcalar[i:i + 16]
            v = ollama.gom([f"{yol} | {p.baslik}\n{p.metin}" for p in grup])
            idler += self.depo.parca_ekle(dosya_id, grup, v)
            self.su_an = f"{yol} okunuyor ({min(i + 16, len(parcalar))}/{len(parcalar)})"
        ozetlenecek = []
        if uz not in _OZET_YOK:
            ozetlenecek = [i for i, p in zip(idler, parcalar) if p.tur == "kod" and len(p.metin) > 150][:300]
        self.depo.is_ekle(dosya_id, o.gorseller, ozetlenecek)
        uyari = o.uyari
        if not parcalar and not o.gorseller:
            uyari = "Dosyada okunacak içerik bulunamadı"
        self.depo.dosya_yaz(yol, st.st_size, st.st_mtime, "hazir", uyari)

    # ---- 2. aşama: görselleri ve kodları modele okut
    def is_yap(self) -> bool:
        """Sıradaki tek işi yapar. İş kalmadıysa False."""
        i = self.depo.siradaki_is()
        if i is None:
            return False
        try:
            if i["tur"] == "gorsel":
                self._gorsel_oku(i)
            else:
                self._ozetle(i)
            self.depo.is_bitti(i["id"])
        except SoruOnce:
            return False
        except Exception as e:
            log.warning("%s: arka plan işi başarısız: %s", i["yol"], e)
            if self.depo.is_ertele(i["id"]) >= 2:
                self.depo.is_bitti(i["id"])
                ne = f"{i['no']}. {'sayfadaki görsel' if i['yer'] == 'sayfa' else 'görsel'}" if i["tur"] == "gorsel" else "Bir kod özeti"
                self.depo.dosya_uyari_ekle(i["dosya_id"], f"{ne} okunamadı.")
        return True

    def _uret(self, mesajlar: list[dict], en_cok: int) -> str:
        parcalar, neden = [], ""
        akis = ollama.sohbet(mesajlar, en_cok=en_cok)
        try:
            for tur, veri in akis:
                if self._soru or self._dur.is_set():
                    raise SoruOnce
                if tur == "metin":
                    parcalar.append(veri)
                elif tur == "bitti":
                    neden = veri["done_reason"]
        finally:
            akis.close()
        metin = "".join(parcalar).strip()
        if not metin:
            raise RuntimeError("model boş cevap verdi")
        return metin + ("\n[metin burada kesildi]" if neden == "length" else "")

    def _gorsel_oku(self, i: dict) -> None:
        self.su_an = f"{i['yol']}: {i['no']}. {'sayfa' if i['yer'] == 'sayfa' else 'görsel'} gözle okunuyor"
        gorsel = readers.gorsel_al(self.kok / i["yol"], i["no"])
        gorev = ("Görseldeki tüm içeriği yazıya dök, sonra ne gösterdiğini bir cümleyle söyle." if i["tam"] else
                 "Sayfadaki düz paragrafları atla; şekil, grafik, şema, fotoğraf ve teknik çizimleri ayrıntılı anlat.")
        metin = self._uret([{"role": "user", "content": _GORSEL_ISTEMI.format(yol=i["yol"], gorev=gorev),
                             "images": [gorsel]}], 2000)
        parcalar = [Parca(m, "gorsel", i["yer"], i["no"], i["no"], i["baslik"] or "")
                    for m in readers.paragraf_bol(metin, 1800)]
        self.depo.parca_ekle(i["dosya_id"], parcalar, ollama.gom([f"{i['yol']} görsel\n{p.metin}" for p in parcalar]))

    def _ozetle(self, i: dict) -> None:
        p = self.depo.parca(i["parca_id"])
        if p is None:
            return
        self.su_an = f"{p.yol}: {p.bas}-{p.son}. satırlar inceleniyor"
        metin = self._uret([{"role": "user", "content": _OZET_ISTEMI.format(
            yol=p.yol, bas=p.bas, son=p.son, kod=p.metin)}], 220)
        self.depo.ozet_yaz(p.id, metin, ollama.gom([metin])[0])
