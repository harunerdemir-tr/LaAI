"""Yerel veritabanı: SQLite içinde vektörler + kelime dizini."""
from __future__ import annotations

import re
import sqlite3
import threading
import unicodedata
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .readers import GorselIs, Parca

_SEMA = """
CREATE TABLE IF NOT EXISTS dosya(
  id INTEGER PRIMARY KEY, yol TEXT UNIQUE, boyut INT, mtime REAL,
  durum TEXT, uyari TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS parca(
  id INTEGER PRIMARY KEY, dosya_id INT, metin TEXT, tur TEXT, yer TEXT, bas INT, son INT,
  baslik TEXT, ozet TEXT DEFAULT '', vektor BLOB, ozet_vektor BLOB);
CREATE INDEX IF NOT EXISTS parca_dosya ON parca(dosya_id);
CREATE TABLE IF NOT EXISTS isler(
  id INTEGER PRIMARY KEY, dosya_id INT, tur TEXT, parca_id INT, no INT, yer TEXT, baslik TEXT,
  tam INT, deneme INT DEFAULT 0);
CREATE VIRTUAL TABLE IF NOT EXISTS kelime USING fts5(yol, metin, tokenize='unicode61');
"""

_DURAK = set(
    "ne nedir nasil hangi kac kacinci neden nicin icin ile ve veya ya da de bu su o bir mi mu var yok olan olarak "
    "gibi gore kadar daha en cok az ise ki ben biz siz sen bana bize bizim nerede nereden nerde kim kimin hangisi "
    "the and for what is are of in to soyle yaz acikla goster listele ver neler midir mudur degeri deger peki".split()
)


def sadelestir(s: str) -> str:
    s = s.replace("İ", "i").replace("I", "i").replace("ı", "i").lower()
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def _dizin_metni(s: str) -> str:
    """telemetriPaketi ve TELEMETRI_PAKETI, 'telemetri' aramasında da bulunsun."""
    ayrik = re.sub(r"(?<=[a-zçğıöşü0-9])(?=[A-ZÇĞİÖŞÜ])", " ", s).replace("_", " ")
    return sadelestir(s) + " " + sadelestir(ayrik)


def sorgu_kelimeleri(soru: str) -> list[str]:
    kelimeler = re.findall(r"\w+", sadelestir(soru))
    return list(dict.fromkeys(k for k in kelimeler if k not in _DURAK and (len(k) > 2 or any(c.isdigit() for c in k))))


def _govde(k: str) -> str:
    """Türkçe ekleri kabaca at: telemetrisinin -> telemetr*"""
    if any(c.isdigit() for c in k) or len(k) <= 5:
        return k
    return k[: min(8, max(5, len(k) - 4))]


@dataclass
class Bulgu:
    id: int
    yol: str
    metin: str
    tur: str
    yer: str
    bas: int
    son: int
    baslik: str
    ozet: str
    benzerlik: float = 0.0
    kelime: bool = False
    puan: float = 0.0


class Depo:
    def __init__(self, yol: Path | str):
        self._db = sqlite3.connect(str(yol), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._kilit = threading.RLock()
        with self._kilit, self._db:
            self._db.executescript(_SEMA)
        self._matris = None  # (parça id'leri, birim vektörler)

    # ---- dosyalar
    def dosyalar(self) -> list[dict]:
        with self._kilit:
            return [dict(r) for r in self._db.execute(
                "SELECT d.*, (SELECT count(*) FROM parca p WHERE p.dosya_id=d.id) AS parca_sayisi, "
                "(SELECT count(*) FROM isler i WHERE i.dosya_id=d.id) AS kalan_is FROM dosya d ORDER BY yol")]

    def dosya_yaz(self, yol: str, boyut: int, mtime: float, durum: str, uyari: str = "") -> int:
        with self._kilit, self._db:
            self._db.execute(
                "INSERT INTO dosya(yol,boyut,mtime,durum,uyari) VALUES(?,?,?,?,?) ON CONFLICT(yol) DO UPDATE SET "
                "boyut=excluded.boyut, mtime=excluded.mtime, durum=excluded.durum, uyari=excluded.uyari",
                (yol, boyut, mtime, durum, uyari))
            return self._db.execute("SELECT id FROM dosya WHERE yol=?", (yol,)).fetchone()[0]

    def dosya_uyari_ekle(self, dosya_id: int, uyari: str) -> None:
        with self._kilit, self._db:
            self._db.execute("UPDATE dosya SET uyari=trim(uyari || ' ' || ?) WHERE id=?", (uyari, dosya_id))

    def icerik_sil(self, dosya_id: int) -> None:
        with self._kilit, self._db:
            self._db.execute("DELETE FROM kelime WHERE rowid IN (SELECT id FROM parca WHERE dosya_id=?)", (dosya_id,))
            self._db.execute("DELETE FROM parca WHERE dosya_id=?", (dosya_id,))
            self._db.execute("DELETE FROM isler WHERE dosya_id=?", (dosya_id,))
            self._matris = None

    def dosya_sil(self, yol: str) -> None:
        with self._kilit:
            r = self._db.execute("SELECT id FROM dosya WHERE yol=?", (yol,)).fetchone()
            if r:
                self.icerik_sil(r[0])
                with self._db:
                    self._db.execute("DELETE FROM dosya WHERE id=?", (r[0],))

    # ---- parçalar
    def parca_ekle(self, dosya_id: int, parcalar: list[Parca], vektorler: np.ndarray) -> list[int]:
        idler = []
        with self._kilit, self._db:
            r = self._db.execute("SELECT yol FROM dosya WHERE id=?", (dosya_id,)).fetchone()
            if r is None:  # dosya bu arada silinmiş
                return []
            for p, v in zip(parcalar, vektorler):
                i = self._db.execute(
                    "INSERT INTO parca(dosya_id,metin,tur,yer,bas,son,baslik,vektor) VALUES(?,?,?,?,?,?,?,?)",
                    (dosya_id, p.metin, p.tur, p.yer, p.bas, p.son, p.baslik, _bayt(v))).lastrowid
                self._db.execute("INSERT INTO kelime(rowid,yol,metin) VALUES(?,?,?)",
                                 (i, _dizin_metni(r[0]), _dizin_metni(f"{p.baslik} {p.metin}")))
                idler.append(i)
            self._matris = None
        return idler

    def ozet_yaz(self, parca_id: int, ozet: str, vektor: np.ndarray) -> None:
        with self._kilit, self._db:
            r = self._db.execute("SELECT p.metin,p.baslik,d.yol FROM parca p JOIN dosya d ON d.id=p.dosya_id "
                                 "WHERE p.id=?", (parca_id,)).fetchone()
            if r is None:
                return
            self._db.execute("UPDATE parca SET ozet=?, ozet_vektor=? WHERE id=?", (ozet, _bayt(vektor), parca_id))
            self._db.execute("DELETE FROM kelime WHERE rowid=?", (parca_id,))
            self._db.execute("INSERT INTO kelime(rowid,yol,metin) VALUES(?,?,?)",
                             (parca_id, _dizin_metni(r["yol"]), _dizin_metni(f"{r['baslik']} {ozet} {r['metin']}")))
            self._matris = None

    def parca(self, parca_id: int) -> Bulgu | None:
        return next(iter(self._getir([parca_id])), None)

    def komsular(self, b: Bulgu) -> list[Bulgu]:
        """Aynı dosyada bu parçaya değen önceki ve sonraki parçalar."""
        with self._kilit:
            idler = [r[0] for r in self._db.execute(
                "SELECT p.id FROM parca p JOIN dosya d ON d.id=p.dosya_id WHERE d.yol=? AND p.tur=? AND p.yer=? "
                "AND p.id<>? AND p.bas<=? AND p.son>=?", (b.yol, b.tur, b.yer, b.id, b.son + 1, b.bas - 1))]
        return self._getir(idler)

    def yerdekiler(self, yol: str, yer: str, bas: int, son: int) -> list[Bulgu]:
        with self._kilit:
            idler = [r[0] for r in self._db.execute(
                "SELECT p.id FROM parca p JOIN dosya d ON d.id=p.dosya_id WHERE d.yol=? AND p.yer=? "
                "AND p.bas<=? AND p.son>=? ORDER BY p.id", (yol, yer, son, bas))]
        return self._getir(idler)

    def _getir(self, idler: list[int]) -> list[Bulgu]:
        if not idler:
            return []
        with self._kilit:
            satirlar = {r["id"]: r for r in self._db.execute(
                "SELECT p.id,d.yol,p.metin,p.tur,p.yer,p.bas,p.son,p.baslik,p.ozet FROM parca p "
                f"JOIN dosya d ON d.id=p.dosya_id WHERE p.id IN ({','.join('?' * len(idler))})", idler)}
        return [Bulgu(**dict(satirlar[i])) for i in idler if i in satirlar]

    # ---- arka plan işleri
    def is_ekle(self, dosya_id: int, gorseller: list[GorselIs], kod_parcalari: list[int]) -> None:
        with self._kilit, self._db:
            self._db.executemany("INSERT INTO isler(dosya_id,tur,no,yer,baslik,tam) VALUES(?,'gorsel',?,?,?,?)",
                                 [(dosya_id, g.no, g.yer, g.baslik, int(g.tam)) for g in gorseller])
            self._db.executemany("INSERT INTO isler(dosya_id,tur,parca_id) VALUES(?,'ozet',?)",
                                 [(dosya_id, p) for p in kod_parcalari])

    def siradaki_is(self) -> dict | None:
        with self._kilit:
            # Önce hiç metni olmayan sayfalar, sonra kod özetleri, sonra diğer görseller.
            r = self._db.execute(
                "SELECT i.*, d.yol FROM isler i JOIN dosya d ON d.id=i.dosya_id ORDER BY i.deneme, "
                "CASE WHEN i.tam=1 THEN 0 WHEN i.tur='ozet' THEN 1 ELSE 2 END, i.id LIMIT 1").fetchone()
            return dict(r) if r else None

    def is_bitti(self, is_id: int) -> None:
        with self._kilit, self._db:
            self._db.execute("DELETE FROM isler WHERE id=?", (is_id,))

    def is_ertele(self, is_id: int) -> int:
        with self._kilit, self._db:
            self._db.execute("UPDATE isler SET deneme=deneme+1 WHERE id=?", (is_id,))
            r = self._db.execute("SELECT deneme FROM isler WHERE id=?", (is_id,)).fetchone()
            return r[0] if r else 0

    # ---- arama
    def _yukle(self):
        if self._matris is None:
            idler, v = [], []
            for r in self._db.execute("SELECT id,vektor,ozet_vektor FROM parca"):
                for b in (r["vektor"], r["ozet_vektor"]):
                    if b:
                        idler.append(r["id"])
                        v.append(np.frombuffer(b, dtype=np.float32))
            self._matris = (np.array(idler), np.vstack(v) if v else np.zeros((0, 1), np.float32))
        return self._matris

    def ara(self, vektor: np.ndarray, soru: str, adet: int = 40) -> list[Bulgu]:
        with self._kilit:
            idler, m = self._yukle()
            if not len(idler):
                return []
            q = np.asarray(vektor, np.float32)
            q = q / (np.linalg.norm(q) or 1)
            benzer: dict[int, float] = {}
            skor = m @ q
            for k in np.argsort(-skor)[: adet * 2]:
                benzer.setdefault(int(idler[k]), float(skor[k]))
            vektor_sira = list(benzer)[:adet]
            kelimeler = sorgu_kelimeleri(soru)
            kelime_sira: list[int] = []
            if kelimeler:
                ifade = " OR ".join(f'"{_govde(k)}"*' for k in kelimeler)
                kelime_sira = [r[0] for r in self._db.execute(
                    "SELECT rowid FROM kelime WHERE kelime MATCH ? ORDER BY bm25(kelime, 0.2, 1.0) LIMIT ?", (ifade, adet))]
            puan: dict[int, float] = {}
            for agirlik, sira in ((1.0, vektor_sira), (0.7, kelime_sira)):
                for n, i in enumerate(sira):
                    puan[i] = puan.get(i, 0) + agirlik / (20 + n)
            secili = sorted(puan, key=lambda i: -puan[i])[:adet]
            bulgular = self._getir(secili)
        kelime_kume = set(kelime_sira)
        for b in bulgular:
            b.puan, b.benzerlik, b.kelime = puan[b.id], benzer.get(b.id, 0.0), b.id in kelime_kume
        return bulgular


def _bayt(v: np.ndarray) -> bytes:
    v = np.asarray(v, np.float32)
    return (v / (np.linalg.norm(v) or 1)).astype(np.float32).tobytes()
