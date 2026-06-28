import customtkinter as ctk
from tkinter import messagebox
import json
import os
import random
import re
import threading
import warnings
from datetime import datetime

os.environ.setdefault("GRPC_VERBOSITY", "ERROR")
warnings.simplefilter("ignore", FutureWarning)
import google.generativeai as genai

# --- Tema ve görsel ayarlar ---
ctk.set_appearance_mode("Dark")
ctk.set_default_color_theme("blue")

KULLANICI_VERISI = "ogrenci_verileri_final.json"


def ortam_degiskeni_oku(*adlar):
    for ad in adlar:
        deger = os.getenv(ad)
        if deger:
            return deger

    if os.name == "nt":
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
                for ad in adlar:
                    try:
                        deger, _ = winreg.QueryValueEx(key, ad)
                        if deger:
                            return deger
                    except FileNotFoundError:
                        pass
        except OSError:
            pass

    return None


def metin_kodlamasini_onar(deger, varsayilan=""):
    if deger is None:
        return varsayilan

    metin = str(deger)
    if any(isaret in metin for isaret in ("Ã", "Å", "Ä")):
        try:
            return metin.encode("latin1").decode("utf-8")
        except UnicodeError:
            return metin

    return metin


def guvenli_int(deger, varsayilan=0):
    try:
        return int(deger)
    except (TypeError, ValueError):
        return varsayilan

# ==========================================
# Gemini API anahtarı kod içinde tutulmaz; ortam değişkeninden okunur.
# PowerShell:
#   setx GEMINI_API_KEY "API_ANAHTARIN"
# İsteğe bağlı model:
#   setx GEMINI_MODEL "gemini-flash-lite-latest"
# ==========================================
API_KEY = ortam_degiskeni_oku("GEMINI_API_KEY", "GOOGLE_API_KEY")
MODEL_NAME = ortam_degiskeni_oku("GEMINI_MODEL") or "gemini-flash-lite-latest"
API_TIMEOUT_SECONDS = 8
ANLATIM_TIMEOUT_SECONDS = 12
GENERATION_CONFIG = {
    "temperature": 0.7,
    "max_output_tokens": 350,
    "response_mime_type": "application/json",
}
ANLATIM_CONFIG = {
    "temperature": 0.5,
    "max_output_tokens": 900,
}
YAZI_ANIMASYON_GECIKME_MS = 18
YAZI_ANIMASYON_PARCA_UZUNLUGU = 3
NOT_KATEGORILERI = ["Genel", "Matematik", "Fen", "Türkçe", "Sosyal", "Yazılım", "İngilizce"]
GOREV_ONCELIKLERI = ["Orta", "Yüksek", "Düşük"]
model = None
metin_model = None
api_baslatma_hatasi = None

try:
    if not API_KEY:
        raise ValueError("GEMINI_API_KEY ortam değişkeni bulunamadı.")
    genai.configure(api_key=API_KEY)
    model = genai.GenerativeModel(MODEL_NAME, generation_config=GENERATION_CONFIG)
    metin_model = genai.GenerativeModel(MODEL_NAME, generation_config=ANLATIM_CONFIG)
except Exception as e:
    api_baslatma_hatasi = e


class OgrenciUygulamasiPremium(ctk.CTk):
    def __init__(self):
        super().__init__()

        self.title("Akıllı Öğrenme Asistanı")
        self.geometry("1040x860")
        self.minsize(900, 720)
        self.kapaniyor = False

        self.veriler = self.kullanici_verisi_yukle()
        self.aktif_soru = None
        self.aktif_ders = None
        self.aktif_anlatim_ders = None
        self.ai_durum = "ders_bekleme"
        self.puan = guvenli_int(self.veriler.get("istatistik", {}).get("puan"), 0)
        self.mod_var = ctk.StringVar(value="Soru")
        self.seviye_var = ctk.StringVar(value="Otomatik seviye")
        self.durum_var = ctk.StringVar(value="Hazır")

        self.yazi_kuyrugu = []
        self.yazi_yaziliyor = False
        self.yazi_animasyon_no = 0
        self.not_duzenleme_indeksi = None
        self.sohbet_gecmisi = {"Soru": [], "Anlatım": []}
        self.txt_displayler = {}
        self.girisler = {}
        self.hizli_butonlar = {"Soru": [], "Anlatım": []}
        self.hizli_ornekler = {
            "Soru": [
                ("Fen: kuvvet", "5. sınıf Fen kuvvet ve hareket soru sor"),
                ("Matematik: yüzde", "LGS Matematik yüzde problemleri soru sor"),
                ("Veri yapıları", "Üniversite veri yapıları soru sor"),
                ("Türkçe: paragraf", "Türkçe paragraf anlamı soru sor"),
            ],
            "Anlatım": [
                ("Renkleri anlat", "Ana sınıfı renkleri anlat"),
                ("Fen: fotosentez", "LGS Fen fotosentezden eksiğim var bana anlat"),
                ("Tarih: inkılaplar", "Lise tarih inkılapları açıkla"),
                ("Veri yapılarını özetle", "Üniversite veri yapılarını özetle"),
            ],
        }

        self.header_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.header_frame.pack(fill="x", padx=22, pady=(18, 8))

        self.lbl_header = ctk.CTkLabel(
            self.header_frame,
            text="Akıllı Öğrenme Asistanı",
            font=ctk.CTkFont(size=26, weight="bold"),
            anchor="w",
        )
        self.lbl_header.pack(side="left", fill="x", expand=True)

        self.lbl_durum_ust = ctk.CTkLabel(
            self.header_frame,
            textvariable=self.durum_var,
            font=ctk.CTkFont(size=13, weight="bold"),
            text_color="#8AB4F8",
        )
        self.lbl_durum_ust.pack(side="right", padx=(12, 0))

        self.tabview = ctk.CTkTabview(self)
        self.tabview.pack(padx=20, pady=(0, 16), fill="both", expand=True)

        self.tabview.add("Özet")
        self.tabview.add("Öğrenme Alanı")
        self.tabview.add("Yanlışlarım")
        self.tabview.add("Ders Notları")
        self.tabview.add("Günlük Program")

        self.arayuz_ozet_olustur()
        self.arayuz_soru_olustur()
        self.arayuz_yanlislar_olustur()
        self.arayuz_notlar_olustur()
        self.arayuz_program_olustur()
        self.ozet_guncelle()

        self.protocol("WM_DELETE_WINDOW", self.kaydet_ve_cik)

    def kullanici_verisi_yukle(self):
        if os.path.exists(KULLANICI_VERISI):
            try:
                with open(KULLANICI_VERISI, "r", encoding="utf-8") as f:
                    veri = json.load(f)
                    if "notlar" not in veri or isinstance(veri["notlar"], str):
                        veri["notlar"] = []
                    if "program" not in veri:
                        veri["program"] = []
                    return self.veri_yapisini_duzenle(veri)
            except Exception:
                pass
        return self.veri_yapisini_duzenle({"notlar": [], "program": []})

    def veri_yapisini_duzenle(self, veri):
        if not isinstance(veri, dict):
            veri = {}

        notlar = veri.get("notlar", [])
        if not isinstance(notlar, list):
            notlar = []

        duzenli_notlar = []
        for not_verisi in notlar:
            if isinstance(not_verisi, dict):
                baslik = metin_kodlamasini_onar(not_verisi.get("baslik") or "Başlıksız not").strip()
                icerik = metin_kodlamasini_onar(not_verisi.get("icerik") or "").strip()
                kategori = metin_kodlamasini_onar(not_verisi.get("kategori") or "Genel").strip()
            else:
                baslik = "Eski not"
                icerik = metin_kodlamasini_onar(not_verisi).strip()
                kategori = "Genel"

            if baslik or icerik:
                duzenli_notlar.append({
                    "baslik": baslik or "Başlıksız not",
                    "icerik": icerik,
                    "kategori": kategori or "Genel",
                })

        program = veri.get("program", [])
        if not isinstance(program, list):
            program = []

        duzenli_program = []
        for gorev in program:
            if isinstance(gorev, dict):
                metin = metin_kodlamasini_onar(gorev.get("gorev") or gorev.get("metin") or "").strip()
                oncelik = metin_kodlamasini_onar(gorev.get("oncelik") or "Orta").strip()
                tamamlandi = bool(gorev.get("tamamlandi", False))
            else:
                metin = metin_kodlamasini_onar(gorev).strip()
                oncelik = "Orta"
                tamamlandi = False

            if metin:
                if oncelik not in GOREV_ONCELIKLERI:
                    oncelik = "Orta"
                duzenli_program.append({
                    "gorev": metin,
                    "oncelik": oncelik,
                    "tamamlandi": tamamlandi,
                })

        istatistik = veri.get("istatistik", {})
        if not isinstance(istatistik, dict):
            istatistik = {}

        duzenli_istatistik = {
            "puan": max(0, guvenli_int(istatistik.get("puan"), 0)),
            "cozulen": max(0, guvenli_int(istatistik.get("cozulen"), 0)),
            "dogru": max(0, guvenli_int(istatistik.get("dogru"), 0)),
            "yanlis": max(0, guvenli_int(istatistik.get("yanlis"), 0)),
        }

        yanlislar = veri.get("yanlislar", [])
        if not isinstance(yanlislar, list):
            yanlislar = []

        duzenli_yanlislar = []
        for kayit in yanlislar:
            if not isinstance(kayit, dict):
                continue

            soru = metin_kodlamasini_onar(kayit.get("soru") or "").strip()
            if not soru:
                continue

            siklar = kayit.get("siklar", [])
            if not isinstance(siklar, list):
                siklar = []

            duzenli_yanlislar.append({
                "tarih": metin_kodlamasini_onar(kayit.get("tarih") or "").strip(),
                "konu": metin_kodlamasini_onar(kayit.get("konu") or "Genel").strip() or "Genel",
                "soru": soru,
                "siklar": [metin_kodlamasini_onar(s).strip() for s in siklar if str(s).strip()][:5],
                "cevap": metin_kodlamasini_onar(kayit.get("cevap") or "").strip().upper()[:1],
                "verilen": metin_kodlamasini_onar(kayit.get("verilen") or "").strip().upper()[:1],
            })

        veri["notlar"] = duzenli_notlar
        veri["program"] = duzenli_program
        veri["istatistik"] = duzenli_istatistik
        veri["yanlislar"] = duzenli_yanlislar[-50:]
        return veri

    def veriyi_kaydet(self):
        try:
            with open(KULLANICI_VERISI, "w", encoding="utf-8") as f:
                json.dump(self.veriler, f, ensure_ascii=False, indent=4)
            return True
        except Exception as e:
            try:
                messagebox.showerror("Kayıt Hatası", f"Veriler kaydedilemedi:\n{e}")
            except Exception:
                pass
            return False

    def kaydet_ve_cik(self):
        self.kapaniyor = True
        if self.veriyi_kaydet():
            self.destroy()
        else:
            self.kapaniyor = False

    def guvenli_after(self, gecikme, callback):
        if getattr(self, "kapaniyor", False):
            return
        try:
            self.after(gecikme, callback)
        except Exception:
            pass

    def arayuz_ozet_olustur(self):
        sekme = self.tabview.tab("Özet")

        f_hero = ctk.CTkFrame(sekme, corner_radius=12)
        f_hero.pack(fill="x", padx=10, pady=(10, 8))
        f_hero.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            f_hero,
            text="Çalışma Kontrol Paneli",
            font=ctk.CTkFont(size=22, weight="bold"),
            anchor="w",
        ).grid(row=0, column=0, sticky="ew", padx=16, pady=(14, 4))

        self.lbl_ozet_oneri = ctk.CTkLabel(
            f_hero,
            text="Bugün kısa bir konu seçip soru çözerek başlayabilirsin.",
            font=ctk.CTkFont(size=14),
            text_color="#B8C1CC",
            anchor="w",
            wraplength=780,
        )
        self.lbl_ozet_oneri.grid(row=1, column=0, sticky="ew", padx=16, pady=(0, 12))

        f_hizli = ctk.CTkFrame(f_hero, fg_color="transparent")
        f_hizli.grid(row=2, column=0, sticky="ew", padx=16, pady=(0, 16))
        for i in range(3):
            f_hizli.grid_columnconfigure(i, weight=1)

        ctk.CTkButton(
            f_hizli,
            text="Soru Çöz",
            height=40,
            font=ctk.CTkFont(weight="bold"),
            command=lambda: self.sekme_ac("Öğrenme Alanı"),
        ).grid(row=0, column=0, sticky="ew", padx=(0, 8))

        ctk.CTkButton(
            f_hizli,
            text="Yanlışları İncele",
            height=40,
            fg_color="#8A6D3B",
            hover_color="#A67C3D",
            command=lambda: self.sekme_ac("Yanlışlarım"),
        ).grid(row=0, column=1, sticky="ew", padx=8)

        ctk.CTkButton(
            f_hizli,
            text="Programı Aç",
            height=40,
            fg_color="#2E3A46",
            hover_color="#3B4A58",
            command=lambda: self.sekme_ac("Günlük Program"),
        ).grid(row=0, column=2, sticky="ew", padx=(8, 0))

        self.ozet_kartlari = {}
        f_kartlar = ctk.CTkFrame(sekme, fg_color="transparent")
        f_kartlar.pack(fill="x", padx=10, pady=8)
        for i in range(4):
            f_kartlar.grid_columnconfigure(i, weight=1)

        kartlar = [
            ("puan", "Puan", "#7EE787"),
            ("cozulen", "Çözülen", "#8AB4F8"),
            ("dogru", "Doğru", "#7EE787"),
            ("yanlis", "Yanlış", "#F85149"),
        ]
        for i, (anahtar, baslik, renk) in enumerate(kartlar):
            kart = ctk.CTkFrame(f_kartlar, corner_radius=12)
            kart.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 6, 0 if i == 3 else 6))
            ctk.CTkLabel(
                kart,
                text=baslik,
                font=ctk.CTkFont(size=13, weight="bold"),
                text_color="#B8C1CC",
            ).pack(anchor="w", padx=14, pady=(12, 0))
            deger = ctk.CTkLabel(
                kart,
                text="0",
                font=ctk.CTkFont(size=28, weight="bold"),
                text_color=renk,
            )
            deger.pack(anchor="w", padx=14, pady=(2, 12))
            self.ozet_kartlari[anahtar] = deger

        f_alt = ctk.CTkFrame(sekme, corner_radius=12)
        f_alt.pack(fill="x", padx=10, pady=(8, 10))
        f_alt.grid_columnconfigure(0, weight=1)

        self.lbl_ozet_program = ctk.CTkLabel(
            f_alt,
            text="Program ilerlemesi: %0",
            font=ctk.CTkFont(size=14, weight="bold"),
            anchor="w",
        )
        self.lbl_ozet_program.grid(row=0, column=0, sticky="ew", padx=16, pady=(14, 4))

        self.ozet_program_progress = ctk.CTkProgressBar(f_alt, height=12)
        self.ozet_program_progress.grid(row=1, column=0, sticky="ew", padx=16, pady=(4, 16))
        self.ozet_program_progress.set(0)

        self.lbl_ozet_detay = ctk.CTkLabel(
            sekme,
            text="",
            font=ctk.CTkFont(size=13),
            text_color="#B8C1CC",
            anchor="w",
            justify="left",
            wraplength=860,
        )
        self.lbl_ozet_detay.pack(fill="x", padx=14, pady=(0, 10))

    def sekme_ac(self, ad):
        try:
            self.tabview.set(ad)
        except Exception:
            pass

    def calisma_onerisi(self):
        yanlislar = self.veriler.get("yanlislar", [])
        bekleyenler = [
            g for g in self.veriler.get("program", [])
            if isinstance(g, dict) and not g.get("tamamlandi")
        ]

        if yanlislar:
            konu = yanlislar[-1].get("konu", "son yanlış yaptığın konu")
            return f"Öneri: Önce '{konu}' konusundaki yanlışını tekrar incele, sonra aynı konudan yeni bir soru çöz."
        if bekleyenler:
            return f"Öneri: Programdaki sıradaki görev '{bekleyenler[0].get('gorev', '')}' ile başlayabilirsin."
        if self.veriler.get("notlar"):
            return "Öneri: Kayıtlı notlarından kısa bir tekrar yapıp ardından 3 soru çöz."
        return "Öneri: Bugün kısa bir konu seç, önce anlatım al, sonra bir soru çöz."

    def ozet_guncelle(self):
        if not hasattr(self, "ozet_kartlari"):
            return

        istatistik = self.veriler.get("istatistik", {})
        cozulen = guvenli_int(istatistik.get("cozulen"), 0)
        dogru = guvenli_int(istatistik.get("dogru"), 0)
        yanlis = guvenli_int(istatistik.get("yanlis"), 0)
        puan = guvenli_int(istatistik.get("puan"), self.puan)

        self.ozet_kartlari["puan"].configure(text=str(puan))
        self.ozet_kartlari["cozulen"].configure(text=str(cozulen))
        self.ozet_kartlari["dogru"].configure(text=str(dogru))
        self.ozet_kartlari["yanlis"].configure(text=str(yanlis))

        toplam_gorev = len(self.veriler.get("program", []))
        tamamlanan = sum(
            1 for g in self.veriler.get("program", [])
            if isinstance(g, dict) and g.get("tamamlandi")
        )
        gorev_orani = tamamlanan / toplam_gorev if toplam_gorev else 0
        dogruluk = int((dogru / cozulen) * 100) if cozulen else 0

        self.lbl_ozet_oneri.configure(text=self.calisma_onerisi())
        self.lbl_ozet_program.configure(
            text=f"Program ilerlemesi: {tamamlanan}/{toplam_gorev} görev tamamlandı (%{int(gorev_orani * 100)})"
        )
        self.ozet_program_progress.set(gorev_orani)
        self.lbl_ozet_detay.configure(
            text=(
                f"Ders notu: {len(self.veriler.get('notlar', []))} kayıt • "
                f"Yanlış arşivi: {len(self.veriler.get('yanlislar', []))} soru • "
                f"Doğruluk oranı: %{dogruluk}"
            )
        )

    def arayuz_yanlislar_olustur(self):
        sekme = self.tabview.tab("Yanlışlarım")

        f_ust = ctk.CTkFrame(sekme, corner_radius=12)
        f_ust.pack(fill="x", padx=10, pady=(10, 8))
        f_ust.grid_columnconfigure(0, weight=1)

        self.lbl_yanlis_ozet = ctk.CTkLabel(
            f_ust,
            text="Yanlış yaptığın sorular burada toplanır.",
            font=ctk.CTkFont(size=16, weight="bold"),
            anchor="w",
        )
        self.lbl_yanlis_ozet.grid(row=0, column=0, sticky="ew", padx=16, pady=14)

        ctk.CTkButton(
            f_ust,
            text="Listeyi Temizle",
            width=130,
            fg_color="#3A3A3A",
            hover_color="#4A4A4A",
            command=self.yanlis_temizle,
        ).grid(row=0, column=1, padx=16, pady=14)

        self.scroll_yanlislar = ctk.CTkScrollableFrame(sekme, label_text="Yanlışlarım")
        self.scroll_yanlislar.pack(fill="both", expand=True, padx=10, pady=10)
        self.yanlislar_listele()

    def yanlislar_listele(self):
        if not hasattr(self, "scroll_yanlislar"):
            return

        for w in self.scroll_yanlislar.winfo_children():
            w.destroy()

        yanlislar = self.veriler.get("yanlislar", [])
        if hasattr(self, "lbl_yanlis_ozet"):
            self.lbl_yanlis_ozet.configure(text=f"Yanlış arşivi: {len(yanlislar)} soru")

        if not yanlislar:
            ctk.CTkLabel(
                self.scroll_yanlislar,
                text="Henüz yanlış kaydın yok. Bu iyi haber.",
                text_color="#B8C1CC",
            ).pack(pady=18)
            return

        for idx, kayit in list(enumerate(yanlislar))[::-1]:
            f_kart = ctk.CTkFrame(self.scroll_yanlislar, corner_radius=8)
            f_kart.pack(fill="x", pady=5, padx=5)

            konu = kayit.get("konu", "Genel")
            tarih = kayit.get("tarih", "")
            ctk.CTkLabel(
                f_kart,
                text=f"{konu} • {tarih}",
                font=ctk.CTkFont(size=12, weight="bold"),
                text_color="#D29922",
                anchor="w",
            ).pack(anchor="w", fill="x", padx=12, pady=(10, 2))

            ctk.CTkLabel(
                f_kart,
                text=kayit.get("soru", ""),
                font=ctk.CTkFont(size=13, weight="bold"),
                anchor="w",
                justify="left",
                wraplength=760,
            ).pack(anchor="w", fill="x", padx=12, pady=(2, 6))

            cevap_bilgisi = f"Senin cevabın: {kayit.get('verilen', '-')}   Doğru cevap: {kayit.get('cevap', '-')}"
            ctk.CTkLabel(
                f_kart,
                text=cevap_bilgisi,
                font=ctk.CTkFont(size=12),
                text_color="#B8C1CC",
                anchor="w",
            ).pack(anchor="w", fill="x", padx=12)

            f_butonlar = ctk.CTkFrame(f_kart, fg_color="transparent")
            f_butonlar.pack(fill="x", padx=12, pady=10)

            ctk.CTkButton(
                f_butonlar,
                text="Bu Konudan Soru Sor",
                width=160,
                height=32,
                command=lambda k=konu: self.yanlis_konudan_tekrar(k),
            ).pack(side="left", padx=(0, 8))

            ctk.CTkButton(
                f_butonlar,
                text="Sil",
                width=70,
                height=32,
                fg_color="#C0392B",
                hover_color="#E74C3C",
                command=lambda i=idx: self.yanlis_sil(i),
            ).pack(side="left")

    def yanlis_konudan_tekrar(self, konu):
        self.aktif_ders = konu or "Genel"
        self.mod_var.set("Soru")
        self.mod_degisti("Soru")
        self.sekme_ac("Öğrenme Alanı")
        self.api_ile_soru_uret()

    def yanlis_sil(self, idx):
        if 0 <= idx < len(self.veriler.get("yanlislar", [])):
            self.veriler["yanlislar"].pop(idx)
            self.yanlislar_listele()
            self.ozet_guncelle()
            self.veriyi_kaydet()

    def yanlis_temizle(self):
        if not self.veriler.get("yanlislar"):
            return
        if messagebox.askyesno("Yanlışları Temizle", "Tüm yanlış kayıtlarını temizlemek istediğine emin misin?"):
            self.veriler["yanlislar"] = []
            self.yanlislar_listele()
            self.ozet_guncelle()
            self.veriyi_kaydet()

    def soru_sonucunu_kaydet(self, dogru, verilen):
        istatistik = self.veriler.setdefault("istatistik", {
            "puan": 0,
            "cozulen": 0,
            "dogru": 0,
            "yanlis": 0,
        })
        istatistik["cozulen"] = guvenli_int(istatistik.get("cozulen"), 0) + 1
        istatistik["puan"] = self.puan

        if dogru:
            istatistik["dogru"] = guvenli_int(istatistik.get("dogru"), 0) + 1
        else:
            istatistik["yanlis"] = guvenli_int(istatistik.get("yanlis"), 0) + 1
            self.veriler.setdefault("yanlislar", []).append({
                "tarih": datetime.now().strftime("%d.%m.%Y %H:%M"),
                "konu": self.aktif_ders or "Genel",
                "soru": self.aktif_soru.get("soru", "") if isinstance(self.aktif_soru, dict) else "",
                "siklar": self.aktif_soru.get("siklar", []) if isinstance(self.aktif_soru, dict) else [],
                "cevap": self.aktif_soru.get("cevap", "") if isinstance(self.aktif_soru, dict) else "",
                "verilen": verilen,
            })
            self.veriler["yanlislar"] = self.veriler["yanlislar"][-50:]

        self.yanlislar_listele()
        self.ozet_guncelle()
        self.veriyi_kaydet()

    def arayuz_soru_olustur(self):
        sekme = self.tabview.tab("Öğrenme Alanı")

        f_panel = ctk.CTkFrame(sekme, corner_radius=12)
        f_panel.pack(fill="x", padx=10, pady=(10, 8))
        f_panel.grid_columnconfigure(0, weight=1)
        f_panel.grid_columnconfigure(1, weight=0)

        f_baslik = ctk.CTkFrame(f_panel, fg_color="transparent")
        f_baslik.grid(row=0, column=0, sticky="ew", padx=16, pady=(14, 8))

        ctk.CTkLabel(
            f_baslik,
            text="Kişisel çalışma alanı",
            font=ctk.CTkFont(size=18, weight="bold"),
            anchor="w",
        ).pack(anchor="w")

        ctk.CTkLabel(
            f_baslik,
            text="Soru çözme ve konu anlatımı ayrı alanlarda ilerler; seviyeyi ortak seçebilirsin.",
            font=ctk.CTkFont(size=13),
            text_color="#B8C1CC",
            anchor="w",
        ).pack(anchor="w", pady=(2, 0))

        f_istatistik = ctk.CTkFrame(f_panel, fg_color="transparent")
        f_istatistik.grid(row=0, column=1, sticky="e", padx=16, pady=(14, 8))

        self.lbl_puan = ctk.CTkLabel(
            f_istatistik,
            text=f"Puan: {self.puan}",
            font=ctk.CTkFont(size=14, weight="bold"),
            text_color="#7EE787",
        )
        self.lbl_puan.pack(anchor="e")

        self.lbl_durum = ctk.CTkLabel(
            f_istatistik,
            textvariable=self.durum_var,
            font=ctk.CTkFont(size=13),
            text_color="#8AB4F8",
        )
        self.lbl_durum.pack(anchor="e", pady=(4, 0))

        f_secimler = ctk.CTkFrame(f_panel, fg_color="transparent")
        f_secimler.grid(row=1, column=0, columnspan=2, sticky="ew", padx=16, pady=(4, 12))
        f_secimler.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(f_secimler, text="Seviye", font=ctk.CTkFont(weight="bold")).grid(row=0, column=0, sticky="w", padx=(0, 8))
        self.seviye_menu = ctk.CTkOptionMenu(
            f_secimler,
            variable=self.seviye_var,
            values=[
                "Otomatik seviye",
                "Ana sınıfı",
                "İlkokul",
                "Ortaokul",
                "Lise",
                "Üniversite",
            ],
            width=160,
        )
        self.seviye_menu.grid(row=0, column=1, sticky="w")

        f_alanlar = ctk.CTkFrame(sekme, fg_color="transparent")
        f_alanlar.pack(padx=10, pady=8, fill="both", expand=True)
        f_alanlar.grid_columnconfigure(0, weight=1, uniform="ogrenme")
        f_alanlar.grid_columnconfigure(1, weight=1, uniform="ogrenme")
        f_alanlar.grid_rowconfigure(0, weight=1)

        self.ogrenme_bolumu_olustur(
            f_alanlar,
            mod="Soru",
            baslik="Soru Çözme",
            aciklama="Konu yaz, yeni soru al; cevap için yalnızca A-E harflerinden birini gönder.",
            sutun=0,
            placeholder="Soru konusu veya cevap harfi yaz...",
            buton_metni="Soru Sor",
        )
        self.ogrenme_bolumu_olustur(
            f_alanlar,
            mod="Anlatım",
            baslik="Konu Anlatımı",
            aciklama="Eksik olduğun konuyu yaz; kısa açıklama, önemli noktalar ve mini örnek al.",
            sutun=1,
            placeholder="Anlatılacak konuyu yaz...",
            buton_metni="Anlat",
        )

        self.ekrana_yaz(
            "SİSTEM",
            "Hoş geldin. Burada konu yazarak soru çözebilir, cevap olarak A-E harflerinden birini gönderebilirsin.",
            mod="Soru",
        )
        self.ekrana_yaz(
            "SİSTEM",
            "Anlatım alanında bir konu yazarsan kısa açıklama, önemli noktalar ve mini örnek hazırlayacağım.",
            mod="Anlatım",
        )

    def ogrenme_bolumu_olustur(self, ebeveyn, mod, baslik, aciklama, sutun, placeholder, buton_metni):
        bolum = ctk.CTkFrame(ebeveyn, corner_radius=12)
        bolum.grid(row=0, column=sutun, sticky="nsew", padx=(0, 6) if sutun == 0 else (6, 0))
        bolum.grid_columnconfigure(0, weight=1)
        bolum.grid_rowconfigure(2, weight=1)

        f_ust = ctk.CTkFrame(bolum, fg_color="transparent")
        f_ust.grid(row=0, column=0, sticky="ew", padx=14, pady=(14, 8))
        f_ust.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            f_ust,
            text=baslik,
            font=ctk.CTkFont(size=17, weight="bold"),
            anchor="w",
        ).grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(
            f_ust,
            text=aciklama,
            font=ctk.CTkFont(size=12),
            text_color="#B8C1CC",
            anchor="w",
            wraplength=360,
            justify="left",
        ).grid(row=1, column=0, sticky="ew", pady=(3, 0))
        ctk.CTkButton(
            f_ust,
            text="Temizle",
            width=78,
            height=32,
            fg_color="#3A3A3A",
            hover_color="#4A4A4A",
            command=lambda m=mod: self.sohbeti_temizle(m),
        ).grid(row=0, column=1, rowspan=2, sticky="e", padx=(10, 0))

        f_ornekler = ctk.CTkFrame(bolum, fg_color="transparent")
        f_ornekler.grid(row=1, column=0, sticky="ew", padx=14, pady=(0, 10))
        f_ornekler.grid_columnconfigure(0, weight=1)
        f_ornekler.grid_columnconfigure(1, weight=1)

        for i, ornek in enumerate(self.hizli_ornekler.get(mod, [])):
            etiket, komut = self.ornek_metinleri(ornek)
            btn = ctk.CTkButton(
                f_ornekler,
                text=etiket,
                height=34,
                fg_color="#2E3A46",
                hover_color="#3B4A58",
                command=lambda metin=komut, m=mod: self.hizli_komut_yaz(metin, m),
            )
            btn.grid(
                row=i // 2,
                column=i % 2,
                sticky="ew",
                padx=(0, 5) if i % 2 == 0 else (5, 0),
                pady=(0, 6),
            )
            self.hizli_butonlar.setdefault(mod, []).append(btn)

        txt = ctk.CTkTextbox(
            bolum,
            font=ctk.CTkFont(size=15),
            corner_radius=10,
            border_width=1,
            border_color="#2E3A46",
            state="disabled",
            wrap="word",
        )
        txt.grid(row=2, column=0, sticky="nsew", padx=14, pady=(0, 10))

        f_giris = ctk.CTkFrame(bolum, fg_color="transparent")
        f_giris.grid(row=3, column=0, sticky="ew", padx=14, pady=(0, 14))
        f_giris.grid_columnconfigure(0, weight=1)

        ent = ctk.CTkEntry(
            f_giris,
            placeholder_text=placeholder,
            height=44,
        )
        ent.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        ent.bind("<Return>", lambda e, m=mod: self.cevap_kontrol(m))

        ctk.CTkButton(
            f_giris,
            text=buton_metni,
            width=106,
            height=44,
            font=ctk.CTkFont(weight="bold"),
            command=lambda m=mod: self.cevap_kontrol(m),
        ).grid(row=0, column=1, sticky="e")

        self.txt_displayler[mod] = txt
        self.girisler[mod] = ent
        if mod == "Soru":
            self.txt_display = txt
            self.ent_cevap = ent

    def durum_guncelle(self, metin):
        try:
            self.durum_var.set(metin)
        except Exception:
            pass

    def puan_guncelle(self):
        if hasattr(self, "lbl_puan"):
            self.lbl_puan.configure(text=f"Puan: {self.puan}")

    def aktif_sohbet_modu(self):
        return "Anlatım" if self.mod_var.get() == "Anlatım" else "Soru"

    def ornek_metinleri(self, ornek):
        if isinstance(ornek, (tuple, list)) and len(ornek) >= 2:
            return str(ornek[0]), str(ornek[1])
        return str(ornek), str(ornek)

    def sohbet_kutusu(self, mod):
        if hasattr(self, "txt_displayler") and mod in self.txt_displayler:
            return self.txt_displayler[mod]
        return getattr(self, "txt_display", None)

    def hizli_ornekleri_guncelle(self):
        if not hasattr(self, "hizli_butonlar") or not isinstance(self.hizli_butonlar, dict):
            return

        for mod, butonlar in self.hizli_butonlar.items():
            ornekler = self.hizli_ornekler.get(mod, [])
            for btn, ornek in zip(butonlar, ornekler):
                etiket, komut = self.ornek_metinleri(ornek)
                btn.configure(text=etiket, command=lambda k=komut, m=mod: self.hizli_komut_yaz(k, m))

    def sohbet_ekranini_yenile(self, mod=None):
        if not hasattr(self, "txt_displayler"):
            return

        self.yazi_animasyon_no += 1
        self.yazi_kuyrugu.clear()
        self.yazi_yaziliyor = False

        modlar = [mod] if mod else list(self.txt_displayler.keys())
        for aktif_mod in modlar:
            kutu = self.sohbet_kutusu(aktif_mod)
            if kutu is None:
                continue
            kutu.configure(state="normal")
            kutu.delete("1.0", "end")
            for baslik, mesaj in self.sohbet_gecmisi.get(aktif_mod, []):
                kutu.insert("end", f"{baslik}: {mesaj}\n\n")
            kutu.configure(state="disabled")
            kutu.see("end")

    def mod_degisti(self, secim):
        self.mod_var.set(secim)
        if secim == "Anlatım":
            self.durum_guncelle("Anlatım modu")
        else:
            self.durum_guncelle("Soru modu")
        self.hizli_ornekleri_guncelle()
        giris = self.girisler.get(secim) if hasattr(self, "girisler") else None
        if giris is not None:
            giris.focus_set()

    def hizli_komut_yaz(self, metin, mod=None):
        mod = mod or self.aktif_sohbet_modu()
        self.mod_var.set(mod)
        giris = self.girisler.get(mod) if hasattr(self, "girisler") else None
        if giris is None:
            giris = getattr(self, "ent_cevap", None)
        if giris is None:
            return
        giris.delete(0, "end")
        giris.insert(0, metin)
        self.cevap_kontrol(mod)

    def sohbeti_temizle(self, mod=None):
        mod = mod or self.aktif_sohbet_modu()
        if mod == "Soru":
            self.aktif_soru = None
            self.aktif_ders = None
            self.ai_durum = "ders_bekleme"
        elif mod == "Anlatım":
            self.aktif_anlatim_ders = None
        self.durum_guncelle("Hazır")
        self.yazi_animasyon_no += 1
        self.yazi_kuyrugu.clear()
        self.yazi_yaziliyor = False
        self.sohbet_gecmisi[mod] = []
        self.sohbet_ekranini_yenile(mod)
        self.ekrana_yaz(
            "SİSTEM",
            "Çalışma alanı temizlendi. Yeni bir konu yazarak başlayabilirsin.",
            mod=mod,
        )

    def seviye_bilgisi(self):
        seviye = self.seviye_var.get()
        if not seviye or seviye == "Otomatik seviye":
            return "Seviyeyi öğrencinin yazdığı ifadeden tahmin et."
        return f"Yanıtı {seviye} düzeyine uygun hazırla."

    def ekrana_yaz(self, kimden, mesaj, mod=None):
        mod = mod or self.aktif_sohbet_modu()
        baslik = "Sen" if kimden == "SEN" else "Asistan"
        self.sohbet_gecmisi.setdefault(mod, []).append((baslik, mesaj))

        if not getattr(self, "kapaniyor", False) and self.sohbet_kutusu(mod) is not None:
            self.yazi_kuyrugu.append((mod, baslik, mesaj))
            if not self.yazi_yaziliyor:
                self.yazi_animasyonunu_baslat(self.yazi_animasyon_no)
            return
        if getattr(self, "kapaniyor", False):
            return
        kutu = self.sohbet_kutusu(mod)
        if kutu is None:
            return
        try:
            kutu.configure(state="normal")
            kutu.insert("end", f"{baslik}: {mesaj}\n\n")
            kutu.configure(state="disabled")
            kutu.see("end")
        except Exception:
            pass

    def yazi_animasyonunu_baslat(self, animasyon_no):
        if getattr(self, "kapaniyor", False) or animasyon_no != self.yazi_animasyon_no:
            return
        if not self.yazi_kuyrugu:
            self.yazi_yaziliyor = False
            return

        self.yazi_yaziliyor = True
        mod, baslik, mesaj = self.yazi_kuyrugu.pop(0)
        if self.sohbet_kutusu(mod) is None:
            self.guvenli_after(
                YAZI_ANIMASYON_GECIKME_MS,
                lambda: self.yazi_animasyonunu_baslat(animasyon_no),
            )
            return
        metin = f"{baslik}: {mesaj}\n\n"
        self.yazi_parca_yaz(metin, 0, animasyon_no, mod)

    def yazi_parca_yaz(self, metin, baslangic, animasyon_no, mod):
        if (
            getattr(self, "kapaniyor", False)
            or animasyon_no != self.yazi_animasyon_no
        ):
            return
        kutu = self.sohbet_kutusu(mod)
        if kutu is None:
            self.yazi_yaziliyor = False
            return
        try:
            kutu.configure(state="normal")
            bitis = baslangic + YAZI_ANIMASYON_PARCA_UZUNLUGU
            kutu.insert("end", metin[baslangic:bitis])
            kutu.configure(state="disabled")
            kutu.see("end")
        except Exception:
            self.yazi_yaziliyor = False
            return

        if bitis < len(metin):
            self.guvenli_after(
                YAZI_ANIMASYON_GECIKME_MS,
                lambda: self.yazi_parca_yaz(metin, bitis, animasyon_no, mod),
            )
        else:
            self.guvenli_after(
                YAZI_ANIMASYON_GECIKME_MS,
                lambda: self.yazi_animasyonunu_baslat(animasyon_no),
            )

    def cevap_kontrol(self, mod=None):
        mod = mod or self.aktif_sohbet_modu()
        self.mod_var.set(mod)
        giris = self.girisler.get(mod) if hasattr(self, "girisler") else None
        if giris is None:
            giris = getattr(self, "ent_cevap", None)
        if giris is None:
            return

        msg = giris.get().strip()
        if not msg:
            return
        giris.delete(0, "end")

        cevap_harfi_mi = msg.upper() in ["A", "B", "C", "D", "E"]
        anlatim_modu = mod == "Anlatım"
        devam_komutu = msg.lower() in ["yeni", "evet", "devam"]

        if devam_komutu:
            self.ekrana_yaz("SEN", msg, mod="Soru")
            self.mod_var.set("Soru")
            if mod == "Anlatım" and self.aktif_anlatim_ders:
                self.aktif_ders = self.aktif_anlatim_ders
            elif not self.aktif_ders and self.aktif_anlatim_ders:
                self.aktif_ders = self.aktif_anlatim_ders
            if not self.aktif_ders:
                self.aktif_ders = "Genel"
            self.api_ile_soru_uret()
            return

        if self.konu_anlatma_istegi_mi(msg) or (anlatim_modu and not (self.ai_durum == "soru_soruldu" and cevap_harfi_mi)):
            self.ekrana_yaz("SEN", msg, mod="Anlatım")
            self.aktif_anlatim_ders = self.konu_adini_cikar(msg)
            self.api_ile_konu_anlat()
            return

        self.ekrana_yaz("SEN", msg, mod="Soru")

        if self.ai_durum == "ders_bekleme":
            self.aktif_ders = self.soru_konusunu_cikar(msg)
            self.api_ile_soru_uret()

        elif self.ai_durum == "soru_soruldu":
            if msg.upper() in ["A", "B", "C", "D", "E"]:
                if msg.upper() == self.aktif_soru["cevap"].upper():
                    self.puan += 10
                    self.puan_guncelle()
                    self.soru_sonucunu_kaydet(True, msg.upper())
                    self.durum_guncelle("Doğru cevap")
                    self.ekrana_yaz(
                        "SİSTEM",
                        f"Tebrikler, doğru cevap!\nToplam puanın: {self.puan}\n\nAynı konudan yeni soru için 'YENİ' yaz veya farklı bir konu adı gir.",
                        mod="Soru",
                    )
                    self.ai_durum = "devam_mi"
                else:
                    self.soru_sonucunu_kaydet(False, msg.upper())
                    self.durum_guncelle("Yanlış cevap")
                    self.ekrana_yaz(
                        "SİSTEM",
                        f"Yanlış cevap. Doğru şık '{self.aktif_soru['cevap']}' olmalıydı.\n\nDevam etmek için 'YENİ' yaz veya farklı bir konu gir.",
                        mod="Soru",
                    )
                    self.ai_durum = "devam_mi"
            else:
                self.ekrana_yaz(
                    "SİSTEM",
                    "Lütfen sadece şıkkın harfini yaz: A, B, C, D veya E.",
                    mod="Soru",
                )

        elif self.ai_durum == "devam_mi":
            if msg.lower() in ["yeni", "evet", "devam"]:
                self.api_ile_soru_uret()
            else:
                self.aktif_ders = self.soru_konusunu_cikar(msg)
                self.api_ile_soru_uret()

    def konu_anlatma_istegi_mi(self, mesaj):
        mesaj = mesaj.lower()
        anahtarlar = [
            "anlat",
            "açıkla",
            "acikla",
            "öğret",
            "ogret",
            "eksiğim",
            "eksigim",
            "eksik",
            "konu anlat",
            "özetle",
            "ozetle",
        ]
        return any(anahtar in mesaj for anahtar in anahtarlar)

    def konu_adini_cikar(self, mesaj):
        konu = mesaj.strip()
        temizlenecekler = [
            r"\bbana\b",
            r"\blütfen\b",
            r"\blutfen\b",
            r"\bşu\b",
            r"\bsu\b",
            r"\bkonudan\b",
            r"\bkonuyu\b",
            r"\bkonu\b",
            r"\beksigim var\b",
            r"\beksiğim var\b",
            r"\beksigim\b",
            r"\beksiğim\b",
            r"\beksik\b",
            r"\banlatır mısın\b",
            r"\banlatir misin\b",
            r"\banlat\b",
            r"\baçıkla\b",
            r"\bacikla\b",
            r"\böğret\b",
            r"\bogret\b",
            r"\bözetle\b",
            r"\bozetle\b",
        ]
        for desen in temizlenecekler:
            konu = re.sub(desen, " ", konu, flags=re.IGNORECASE)
        konu = re.sub(r"\s+", " ", konu).strip(" .,:;!?")
        kelimeler = []
        for kelime in konu.split():
            temiz_kelime = kelime
            for ek in ["den", "dan", "ten", "tan"]:
                if len(temiz_kelime) > len(ek) + 3 and temiz_kelime.lower().endswith(ek):
                    temiz_kelime = temiz_kelime[:-len(ek)]
                    break
            kelimeler.append(temiz_kelime)
        konu = " ".join(kelimeler)
        return konu or self.aktif_ders or "Genel konu"

    def soru_konusunu_cikar(self, mesaj):
        konu = mesaj.strip()
        temizlenecekler = [
            r"\bbana\b",
            r"\blütfen\b",
            r"\blutfen\b",
            r"\bsoru sor\b",
            r"\bsoru çöz\b",
            r"\bsoru coz\b",
            r"\btest yap\b",
            r"\bquiz yap\b",
            r"\bçalıştır\b",
            r"\bcalistir\b",
        ]
        for desen in temizlenecekler:
            konu = re.sub(desen, " ", konu, flags=re.IGNORECASE)
        konu = re.sub(r"\s+", " ", konu).strip(" .,:;!?")
        return konu or mesaj.strip()

    def api_ile_konu_anlat(self):
        konu = self.aktif_anlatim_ders or self.aktif_ders or "Genel konu"
        self.mod_var.set("Anlatım")
        self.durum_guncelle("Anlatım hazırlanıyor")
        self.ekrana_yaz(
            "SİSTEM",
            f"'{konu}' konusunu kısa ve anlaşılır şekilde hazırlıyorum...",
            mod="Anlatım",
        )
        threading.Thread(target=self._arka_plan_konu_anlatimi, args=(konu,), daemon=True).start()

    def yerel_konu_anlatimi(self, konu=None):
        konu = konu or self.aktif_anlatim_ders or self.aktif_ders or "Bu konu"
        return (
            f"{konu} için hızlı anlatım:\n\n"
            f"{self.seviye_bilgisi()}\n"
            "1. Önce konunun temel kavramlarını öğren.\n"
            "2. Sonra bu kavramların hangi soru tiplerinde kullanıldığını gör.\n"
            "3. En çok karıştırdığın noktaları küçük notlar halinde yaz.\n"
            "4. Ardından 3-5 örnek soru çöz ve yanlışlarını incele.\n\n"
            "Mini örnek: Konu sana zor geliyorsa önce tanımı oku, sonra bir örnek üzerinden adım adım uygula. "
            "Hazırsan bu konudan soru çözmek için 'YENİ' yazabilirsin."
        )

    def _arka_plan_konu_anlatimi(self, konu):
        if metin_model is None:
            anlatim = self.yerel_konu_anlatimi(konu)
            self.guvenli_after(0, lambda a=anlatim: self.ekrana_yaz("SİSTEM", a, mod="Anlatım"))
            self.guvenli_after(0, lambda: self.durum_guncelle("Anlatım hazır"))
            return

        prompt = f"""
Konu: {konu}
{self.seviye_bilgisi()}
Öğrencinin bu konuda eksiği var. Türkçe, sade ve kısa anlat.
Format:
Kısa açıklama
Önemli noktalar
Mini örnek
Sık yapılan hata
En sonda: Bu konudan soru çözmek için 'YENİ' yaz.
"""

        try:
            response = metin_model.generate_content(
                prompt,
                request_options={"timeout": ANLATIM_TIMEOUT_SECONDS},
            )
            anlatim = response.text.strip()
            if not anlatim:
                anlatim = self.yerel_konu_anlatimi(konu)
        except Exception:
            anlatim = self.yerel_konu_anlatimi(konu)

        self.guvenli_after(0, lambda a=anlatim: self.ekrana_yaz("SİSTEM", a, mod="Anlatım"))
        self.guvenli_after(0, lambda: self.durum_guncelle("Anlatım hazır"))

    def api_ile_soru_uret(self):
        self.mod_var.set("Soru")
        self.ai_durum = "bekliyor"
        self.durum_guncelle("Soru hazırlanıyor")
        self.ekrana_yaz(
            "SİSTEM",
            f"'{self.aktif_ders}' konusu için yapay zeka yeni bir soru üretiyor, lütfen bekle...",
            mod="Soru",
        )

        threading.Thread(target=self._arka_plan_api_istegi, daemon=True).start()

    def soru_verisini_hazirla(self, veri):
        if isinstance(veri, list):
            if not veri:
                raise ValueError("API boş liste döndürdü.")
            veri = veri[0]

        if not isinstance(veri, dict):
            raise ValueError("API beklenen JSON nesnesini döndürmedi.")

        soru = str(
            veri.get("soru")
            or veri.get("question")
            or veri.get("Soru")
            or ""
        ).strip()
        siklar = (
            veri.get("siklar")
            or veri.get("şıklar")
            or veri.get("secenekler")
            or veri.get("seçenekler")
            or veri.get("options")
            or []
        )
        cevap_raw = str(
            veri.get("cevap")
            or veri.get("doğru_cevap")
            or veri.get("dogru_cevap")
            or veri.get("correct_answer")
            or veri.get("answer")
            or ""
        ).strip().upper()
        cevap = cevap_raw[:1]

        if isinstance(siklar, dict):
            siklar = [f"{harf}) {metin}" for harf, metin in siklar.items()]

        if isinstance(siklar, list) and len(siklar) == 4:
            siklar.append("E) Hiçbiri")

        if not soru or not isinstance(siklar, list) or len(siklar) < 5 or cevap not in ["A", "B", "C", "D", "E"]:
            raise ValueError("API eksik soru formatı döndürdü.")

        return {
            "soru": soru,
            "siklar": [str(s).strip() for s in siklar[:5]],
            "cevap": cevap,
        }

    def yerel_hizli_soru_uret(self):
        konu = self.aktif_ders or "Genel"
        konu_kucuk = konu.lower()

        if "matematik" in konu_kucuk:
            return random.choice([
                {
                    "soru": f"{konu} için hızlı soru: 12 x 8 işleminin sonucu kaçtır?",
                    "siklar": ["A) 84", "B) 96", "C) 108", "D) 112", "E) 128"],
                    "cevap": "B",
                },
                {
                    "soru": f"{konu} için hızlı soru: 45 sayısının yüzde 20'si kaçtır?",
                    "siklar": ["A) 6", "B) 8", "C) 9", "D) 12", "E) 15"],
                    "cevap": "C",
                },
                {
                    "soru": f"{konu} için hızlı soru: Bir sayının 3 katının 6 fazlası 24 ise sayı kaçtır?",
                    "siklar": ["A) 4", "B) 5", "C) 6", "D) 7", "E) 8"],
                    "cevap": "C",
                },
            ])

        if "fen" in konu_kucuk:
            return random.choice([
                {
                    "soru": f"{konu} için hızlı soru: Bitkilerin fotosentez yaparken kullandığı temel gaz hangisidir?",
                    "siklar": ["A) Oksijen", "B) Karbondioksit", "C) Azot", "D) Helyum", "E) Hidrojen"],
                    "cevap": "B",
                },
                {
                    "soru": f"{konu} için hızlı soru: Elektrik devresinde ampulün yanması için hangisi gereklidir?",
                    "siklar": ["A) Açık anahtar", "B) Kopuk kablo", "C) Kapalı devre", "D) Boş pil yatağı", "E) Yalıtkan halka"],
                    "cevap": "C",
                },
                {
                    "soru": f"{konu} için hızlı soru: Maddenin taneciklerinin en düzenli olduğu hal hangisidir?",
                    "siklar": ["A) Gaz", "B) Sıvı", "C) Katı", "D) Plazma", "E) Buhar"],
                    "cevap": "C",
                },
            ])

        return random.choice([
            {
                "soru": f"{konu} konusunu çalışırken en doğru yöntem hangisidir?",
                "siklar": [
                    "A) Konuyu hiç tekrar etmemek",
                    "B) Önce temel kavramları öğrenip sonra soru çözmek",
                    "C) Sadece cevap anahtarına bakmak",
                    "D) Yanlışları incelememek",
                    "E) Konudan bağımsız ezber yapmak",
                ],
                "cevap": "B",
            },
            {
                "soru": f"{konu} konusunda kalıcı öğrenme için hangisi daha etkilidir?",
                "siklar": [
                    "A) Tek sefer okuyup bırakmak",
                    "B) Aralıklı tekrar ve örnek çözmek",
                    "C) Yanlışları silmek",
                    "D) Sadece ezber yapmak",
                    "E) Konuyu karıştırmadan geçmek",
                ],
                "cevap": "B",
            },
        ])

    def _arka_plan_api_istegi(self):
        if model is None:
            hata = str(api_baslatma_hatasi or "Gemini modeli başlatılamadı.")
            self.aktif_soru = self.yerel_hizli_soru_uret()
            self.guvenli_after(
                0,
                lambda h=hata: self.ekrana_yaz(
                    "SİSTEM",
                    "API hazır değil, bu yüzden yerel yedek soru kullanıyorum.\n"
                    f"{h}\n\n"
                    "Gemini ile daha çeşitli sorular için PowerShell'de şu komutu çalıştırabilirsin:\n"
                    'setx GEMINI_API_KEY "API_ANAHTARIN"\n'
                    "Sonra VS Code'u veya terminali kapatıp yeniden aç.",
                    mod="Soru",
                ),
            )
            self.guvenli_after(0, self.soruyu_ekrana_bas)
            return

        prompt = f"""
Konu: {self.aktif_ders}
{self.seviye_bilgisi()}
Türkçe, kısa 1 soru üret. 4 şık yeterli. Sadece JSON:
{{
  "soru": "...",
  "siklar": ["A) ...", "B) ...", "C) ...", "D) ..."],
  "cevap": "A"
}}
"""

        try:
            response = model.generate_content(prompt, request_options={"timeout": API_TIMEOUT_SECONDS})
            temiz_metin = response.text.replace("```json", "").replace("```", "").strip()
            self.aktif_soru = self.soru_verisini_hazirla(json.loads(temiz_metin))

            self.guvenli_after(0, self.soruyu_ekrana_bas)

        except Exception as e:
            self.aktif_soru = self.yerel_hizli_soru_uret()
            self.guvenli_after(
                0,
                lambda: self.ekrana_yaz(
                    "SİSTEM",
                    "API zamanında yanıt vermedi, yerel yedek soru gösteriyorum.",
                    mod="Soru",
                ),
            )
            self.guvenli_after(0, self.soruyu_ekrana_bas)

    def soruyu_ekrana_bas(self):
        if getattr(self, "kapaniyor", False):
            return
        icerik = (
            f"[{self.aktif_ders.upper()} SORUSU]\n\n"
            f"{self.aktif_soru['soru']}\n\n"
            + "\n".join(self.aktif_soru["siklar"])
        )
        self.ekrana_yaz("SİSTEM", icerik, mod="Soru")
        self.ai_durum = "soru_soruldu"
        self.durum_guncelle("Soru hazır")

    def arayuz_notlar_olustur(self):
        sekme = self.tabview.tab("Ders Notları")
        sekme.grid_columnconfigure(0, weight=3)
        sekme.grid_columnconfigure(1, weight=2)
        sekme.grid_rowconfigure(0, weight=1)

        f_editor = ctk.CTkFrame(sekme, corner_radius=12)
        f_editor.grid(row=0, column=0, padx=10, pady=10, sticky="nsew")

        self.lbl_not_editor = ctk.CTkLabel(
            f_editor,
            text="Yeni Not Oluştur",
            font=ctk.CTkFont(size=16, weight="bold"),
        )
        self.lbl_not_editor.pack(pady=12)

        self.ent_not_baslik = ctk.CTkEntry(
            f_editor,
            placeholder_text="Not başlığı. Örnek: C# - Değişkenler",
            height=40,
        )
        self.ent_not_baslik.pack(fill="x", padx=15, pady=5)

        f_kategori = ctk.CTkFrame(f_editor, fg_color="transparent")
        f_kategori.pack(fill="x", padx=15, pady=(4, 6))

        ctk.CTkLabel(
            f_kategori,
            text="Kategori",
            font=ctk.CTkFont(weight="bold"),
        ).pack(side="left", padx=(0, 10))

        self.not_kategori_var = ctk.StringVar(value="Genel")
        self.not_kategori_menu = ctk.CTkOptionMenu(
            f_kategori,
            variable=self.not_kategori_var,
            values=NOT_KATEGORILERI,
            width=170,
        )
        self.not_kategori_menu.pack(side="left")

        self.txt_not_icerik = ctk.CTkTextbox(
            f_editor,
            font=ctk.CTkFont(size=14),
            wrap="word",
            corner_radius=8,
        )
        self.txt_not_icerik.pack(fill="both", expand=True, padx=15, pady=10)

        f_not_butonlar = ctk.CTkFrame(f_editor, fg_color="transparent")
        f_not_butonlar.pack(fill="x", padx=15, pady=15)

        self.btn_not_kaydet = ctk.CTkButton(
            f_not_butonlar,
            text="NOTU LİSTEYE EKLE",
            height=42,
            font=ctk.CTkFont(weight="bold"),
            command=self.not_kaydet,
        )
        self.btn_not_kaydet.pack(side="left", fill="x", expand=True, padx=(0, 8))

        self.btn_not_iptal = ctk.CTkButton(
            f_not_butonlar,
            text="Temizle",
            width=90,
            height=42,
            fg_color="#3A3A3A",
            hover_color="#4A4A4A",
            command=self.not_formunu_temizle,
        )
        self.btn_not_iptal.pack(side="right")

        f_liste = ctk.CTkFrame(sekme, corner_radius=12)
        f_liste.grid(row=0, column=1, padx=10, pady=10, sticky="nsew")

        lbl_liste = ctk.CTkLabel(
            f_liste,
            text="Kayıtlı Ders Notlarım",
            font=ctk.CTkFont(size=16, weight="bold"),
        )
        lbl_liste.pack(pady=12)

        self.ent_not_ara = ctk.CTkEntry(
            f_liste,
            placeholder_text="Notlarda ara...",
            height=36,
        )
        self.ent_not_ara.pack(fill="x", padx=10, pady=(0, 8))
        self.ent_not_ara.bind("<KeyRelease>", self.not_arama_degisti)

        self.scroll_notlar = ctk.CTkScrollableFrame(f_liste, label_text="Notlarım")
        self.scroll_notlar.pack(fill="both", expand=True, padx=10, pady=10)

        self.notlar_listele()

    def not_kaydet(self):
        baslik = self.ent_not_baslik.get().strip()
        icerik = self.txt_not_icerik.get("1.0", "end-1c").strip()
        kategori = self.not_kategori_var.get().strip() or "Genel"
        if not baslik or not icerik:
            messagebox.showwarning(
                "Eksik Alan",
                "Lütfen notuna hem bir başlık hem de içerik yaz.",
            )
            return

        not_verisi = {"baslik": baslik, "icerik": icerik, "kategori": kategori}
        if self.not_duzenleme_indeksi is not None and 0 <= self.not_duzenleme_indeksi < len(self.veriler["notlar"]):
            self.veriler["notlar"][self.not_duzenleme_indeksi] = not_verisi
            mesaj = "Notun başarıyla güncellendi."
        else:
            self.veriler["notlar"].append(not_verisi)
            mesaj = "Notun başarıyla panele eklendi."

        self.not_formunu_temizle()
        self.notlar_listele()
        self.ozet_guncelle()
        self.veriyi_kaydet()
        messagebox.showinfo("Başarılı", mesaj)

    def not_formunu_temizle(self):
        self.not_duzenleme_indeksi = None
        self.lbl_not_editor.configure(text="Yeni Not Oluştur")
        self.btn_not_kaydet.configure(text="NOTU LİSTEYE EKLE")
        self.not_kategori_var.set("Genel")
        self.ent_not_baslik.delete(0, "end")
        self.txt_not_icerik.delete("1.0", "end")

    def not_arama_degisti(self, event=None):
        self.notlar_listele()

    def notlar_listele(self):
        for w in self.scroll_notlar.winfo_children():
            w.destroy()

        arama = ""
        if hasattr(self, "ent_not_ara"):
            arama = self.ent_not_ara.get().strip().lower()

        eslesen_notlar = []
        for i, n in enumerate(self.veriler["notlar"]):
            baslik = str(n.get("baslik", "Başlıksız not"))
            icerik = str(n.get("icerik", ""))
            kategori = str(n.get("kategori", "Genel"))
            aranacak_metin = f"{baslik} {icerik} {kategori}".lower()
            if not arama or arama in aranacak_metin:
                eslesen_notlar.append((i, baslik, icerik, kategori))

        if not eslesen_notlar:
            ctk.CTkLabel(
                self.scroll_notlar,
                text="Henüz eşleşen not yok.",
                text_color="#B8C1CC",
            ).pack(pady=18)
            return

        for i, baslik, icerik, kategori in eslesen_notlar:
            f_kart = ctk.CTkFrame(
                self.scroll_notlar,
                fg_color=["#F2F2F2", "#2B2B2B"],
                corner_radius=8,
            )
            f_kart.pack(fill="x", pady=4, padx=5)

            f_bilgi = ctk.CTkFrame(f_kart, fg_color="transparent")
            f_bilgi.pack(side="left", fill="x", expand=True, padx=10, pady=8)

            lbl_b = ctk.CTkLabel(
                f_bilgi,
                text=baslik,
                font=ctk.CTkFont(weight="bold"),
                anchor="w",
            )
            lbl_b.pack(anchor="w", fill="x")

            onizleme = icerik.replace("\n", " ").strip()
            if len(onizleme) > 85:
                onizleme = onizleme[:85].rstrip() + "..."

            ctk.CTkLabel(
                f_bilgi,
                text=f"{kategori} • {onizleme or 'İçerik yok'}",
                font=ctk.CTkFont(size=12),
                text_color="#B8C1CC",
                anchor="w",
            ).pack(anchor="w", fill="x", pady=(2, 0))

            f_butonlar = ctk.CTkFrame(f_kart, fg_color="transparent")
            f_butonlar.pack(side="right", padx=5)

            btn_oku = ctk.CTkButton(
                f_butonlar,
                text="Oku",
                width=45,
                height=28,
                fg_color="#2980B9",
                hover_color="#3498DB",
                command=lambda idx=i: self.not_oku(idx),
            )
            btn_oku.pack(side="left", padx=2)

            btn_duzenle = ctk.CTkButton(
                f_butonlar,
                text="Düzenle",
                width=70,
                height=28,
                fg_color="#8A6D3B",
                hover_color="#A67C3D",
                command=lambda idx=i: self.not_duzenle(idx),
            )
            btn_duzenle.pack(side="left", padx=2)

            btn_sil = ctk.CTkButton(
                f_butonlar,
                text="Sil",
                width=45,
                height=28,
                fg_color="#C0392B",
                hover_color="#E74C3C",
                command=lambda idx=i: self.not_sil(idx),
            )
            btn_sil.pack(side="left", padx=2)

    def not_duzenle(self, idx):
        n = self.veriler["notlar"][idx]
        self.not_duzenleme_indeksi = idx
        self.lbl_not_editor.configure(text="Notu Düzenle")
        self.btn_not_kaydet.configure(text="NOTU GÜNCELLE")
        self.ent_not_baslik.delete(0, "end")
        self.ent_not_baslik.insert(0, n.get("baslik", ""))
        self.not_kategori_var.set(n.get("kategori", "Genel"))
        self.txt_not_icerik.delete("1.0", "end")
        self.txt_not_icerik.insert("1.0", n.get("icerik", ""))
        self.ent_not_baslik.focus()

    def not_oku(self, idx):
        n = self.veriler["notlar"][idx]
        pencere = ctk.CTkToplevel(self)
        pencere.title(f"Ders Notu: {n.get('baslik', 'Başlıksız not')}")
        pencere.geometry("500x450")
        pencere.transient(self)

        lbl = ctk.CTkLabel(
            pencere,
            text=n.get("baslik", "Başlıksız not").upper(),
            font=ctk.CTkFont(size=16, weight="bold"),
        )
        lbl.pack(pady=(15, 4), padx=15)

        ctk.CTkLabel(
            pencere,
            text=f"Kategori: {n.get('kategori', 'Genel')}",
            font=ctk.CTkFont(size=12),
            text_color="#B8C1CC",
        ).pack(pady=(0, 8), padx=15)

        txt = ctk.CTkTextbox(
            pencere,
            font=ctk.CTkFont(size=14),
            wrap="word",
            corner_radius=8,
        )
        txt.pack(fill="both", expand=True, padx=15, pady=10)
        txt.insert("1.0", n.get("icerik", ""))
        txt.configure(state="disabled")

    def not_sil(self, idx):
        if messagebox.askyesno("Notu Sil", "Bu ders notunu silmek istediğine emin misin?"):
            self.veriler["notlar"].pop(idx)
            if self.not_duzenleme_indeksi == idx:
                self.not_formunu_temizle()
            elif self.not_duzenleme_indeksi is not None and self.not_duzenleme_indeksi > idx:
                self.not_duzenleme_indeksi -= 1
            self.notlar_listele()
            self.ozet_guncelle()
            self.veriyi_kaydet()

    def arayuz_program_olustur(self):
        sekme = self.tabview.tab("Günlük Program")
        f = ctk.CTkFrame(sekme, fg_color="transparent")
        f.pack(padx=10, pady=(10, 6), fill="x")
        f.grid_columnconfigure(0, weight=1)

        self.ent_gorev = ctk.CTkEntry(
            f,
            placeholder_text="Yapılacak bir görev ekle...",
            height=40,
        )
        self.ent_gorev.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self.ent_gorev.bind("<Return>", lambda e: self.gorev_ekle())

        self.gorev_oncelik_var = ctk.StringVar(value="Orta")
        self.gorev_oncelik_menu = ctk.CTkOptionMenu(
            f,
            variable=self.gorev_oncelik_var,
            values=GOREV_ONCELIKLERI,
            width=120,
        )
        self.gorev_oncelik_menu.grid(row=0, column=1, padx=(0, 8))

        ctk.CTkButton(
            f,
            text="EKLE",
            width=90,
            height=40,
            command=self.gorev_ekle,
        ).grid(row=0, column=2)

        f_ozet = ctk.CTkFrame(sekme, fg_color="transparent")
        f_ozet.pack(fill="x", padx=10, pady=(0, 6))

        self.lbl_program_ozet = ctk.CTkLabel(
            f_ozet,
            text="Bugün için görev yok.",
            font=ctk.CTkFont(size=13, weight="bold"),
            text_color="#8AB4F8",
        )
        self.lbl_program_ozet.pack(anchor="w")

        self.program_progress = ctk.CTkProgressBar(f_ozet, height=10)
        self.program_progress.pack(fill="x", pady=(6, 0))
        self.program_progress.set(0)

        self.scroll_program = ctk.CTkScrollableFrame(
            sekme,
            label_text="Bugün Yapılacaklar",
        )
        self.scroll_program.pack(padx=10, pady=10, fill="both", expand=True)
        self.program_listele()

    def gorev_ekle(self):
        g = self.ent_gorev.get().strip()
        if g:
            self.veriler["program"].append({
                "gorev": g,
                "oncelik": self.gorev_oncelik_var.get(),
                "tamamlandi": False,
            })
            self.ent_gorev.delete(0, "end")
            self.gorev_oncelik_var.set("Orta")
            self.program_listele()
            self.ozet_guncelle()
            self.veriyi_kaydet()

    def program_listele(self):
        for w in self.scroll_program.winfo_children():
            w.destroy()

        if not self.veriler["program"]:
            ctk.CTkLabel(
                self.scroll_program,
                text="Bugün için görev ekleyebilirsin.",
                text_color="#B8C1CC",
            ).pack(pady=18)
            self.program_ozet_guncelle()
            return

        for i, g in enumerate(self.veriler["program"]):
            if not isinstance(g, dict):
                g = {"gorev": str(g), "oncelik": "Orta", "tamamlandi": False}
                self.veriler["program"][i] = g

            tamamlandi = bool(g.get("tamamlandi", False))
            f = ctk.CTkFrame(
                self.scroll_program,
                fg_color="#24322A" if tamamlandi else ["#F2F2F2", "#2B2B2B"],
                corner_radius=8,
            )
            f.pack(fill="x", pady=4, padx=5)

            secili = ctk.BooleanVar(value=tamamlandi)
            chk = ctk.CTkCheckBox(
                f,
                text=g.get("gorev", ""),
                variable=secili,
                command=lambda idx=i, var=secili: self.gorev_tamamlandi_degistir(idx, var.get()),
            )
            chk.pack(side="left", fill="x", expand=True, padx=10, pady=8)

            oncelik = g.get("oncelik", "Orta")
            ctk.CTkLabel(
                f,
                text=oncelik,
                text_color=self.gorev_oncelik_rengi(oncelik),
                font=ctk.CTkFont(size=12, weight="bold"),
                width=64,
            ).pack(side="left", padx=6)

            ctk.CTkButton(
                f,
                text="Sil",
                width=50,
                fg_color="#C0392B",
                command=lambda idx=i: self.gorev_sil(idx),
            ).pack(side="right")

        self.program_ozet_guncelle()

    def gorev_tamamlandi_degistir(self, idx, tamamlandi):
        if 0 <= idx < len(self.veriler["program"]):
            self.veriler["program"][idx]["tamamlandi"] = bool(tamamlandi)
            self.program_listele()
            self.veriyi_kaydet()

    def gorev_oncelik_rengi(self, oncelik):
        renkler = {
            "Yüksek": "#F85149",
            "Orta": "#D29922",
            "Düşük": "#7EE787",
        }
        return renkler.get(oncelik, "#8AB4F8")

    def program_ozet_guncelle(self):
        toplam = len(self.veriler["program"])
        tamamlanan = sum(1 for g in self.veriler["program"] if isinstance(g, dict) and g.get("tamamlandi"))
        oran = tamamlanan / toplam if toplam else 0

        if hasattr(self, "lbl_program_ozet"):
            if toplam:
                self.lbl_program_ozet.configure(
                    text=f"Bugün {toplam} görev var. {tamamlanan} tanesi tamamlandı. İlerleme: %{int(oran * 100)}"
                )
            else:
                self.lbl_program_ozet.configure(text="Bugün için görev yok.")

        if hasattr(self, "program_progress"):
            self.program_progress.set(oran)

        self.ozet_guncelle()

    def gorev_sil(self, idx):
        self.veriler["program"].pop(idx)
        self.program_listele()
        self.ozet_guncelle()
        self.veriyi_kaydet()


if __name__ == "__main__":
    app = OgrenciUygulamasiPremium()
    app.mainloop()
