import argparse
import json
import os
import random
import re
import socket
import warnings
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock
from urllib.parse import urlparse

os.environ.setdefault("GRPC_VERBOSITY", "ERROR")
warnings.simplefilter("ignore", FutureWarning)

try:
    import google.generativeai as genai
except Exception:
    genai = None


KULLANICI_VERISI = "ogrenci_verileri_final.json"
MODEL_NAME = os.getenv("GEMINI_MODEL") or "gemini-flash-lite-latest"
API_TIMEOUT_SECONDS = 8
ANLATIM_TIMEOUT_SECONDS = 12
NOT_KATEGORILERI = ["Genel", "Matematik", "Fen", "Türkçe", "Sosyal", "Yazılım", "İngilizce"]
GOREV_ONCELIKLERI = ["Orta", "Yüksek", "Düşük"]

DATA_LOCK = Lock()
model = None
metin_model = None
api_baslatma_hatasi = None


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


def api_modellerini_baslat():
    global model, metin_model, api_baslatma_hatasi

    api_key = ortam_degiskeni_oku("GEMINI_API_KEY", "GOOGLE_API_KEY")
    try:
        if genai is None:
            raise ValueError("google-generativeai paketi bulunamadı.")
        if not api_key:
            raise ValueError("GEMINI_API_KEY ortam değişkeni bulunamadı.")

        genai.configure(api_key=api_key)
        model = genai.GenerativeModel(
            MODEL_NAME,
            generation_config={
                "temperature": 0.7,
                "max_output_tokens": 350,
                "response_mime_type": "application/json",
            },
        )
        metin_model = genai.GenerativeModel(
            MODEL_NAME,
            generation_config={
                "temperature": 0.5,
                "max_output_tokens": 900,
            },
        )
        api_baslatma_hatasi = None
    except Exception as e:
        model = None
        metin_model = None
        api_baslatma_hatasi = e


def veri_yapisini_duzenle(veri):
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

    def guvenli_int(deger):
        try:
            return int(deger)
        except (TypeError, ValueError):
            return 0

    duzenli_istatistik = {
        "puan": max(0, guvenli_int(istatistik.get("puan"))),
        "cozulen": max(0, guvenli_int(istatistik.get("cozulen"))),
        "dogru": max(0, guvenli_int(istatistik.get("dogru"))),
        "yanlis": max(0, guvenli_int(istatistik.get("yanlis"))),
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

    return {
        "notlar": duzenli_notlar,
        "program": duzenli_program,
        "istatistik": duzenli_istatistik,
        "yanlislar": duzenli_yanlislar[-50:],
    }


def verileri_yukle():
    if os.path.exists(KULLANICI_VERISI):
        try:
            with open(KULLANICI_VERISI, "r", encoding="utf-8") as f:
                return veri_yapisini_duzenle(json.load(f))
        except Exception:
            pass
    return veri_yapisini_duzenle({"notlar": [], "program": []})


def verileri_kaydet(veri):
    with open(KULLANICI_VERISI, "w", encoding="utf-8") as f:
        json.dump(veri_yapisini_duzenle(veri), f, ensure_ascii=False, indent=4)


def seviye_bilgisi(seviye):
    if not seviye or seviye == "Otomatik seviye":
        return "Seviyeyi öğrencinin yazdığı ifadeden tahmin et."
    return f"Yanıtı {seviye} düzeyine uygun hazırla."


def konu_anlatma_istegi_mi(mesaj):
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


def konu_adini_cikar(mesaj):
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
    return konu or mesaj.strip()


def soru_konusunu_cikar(mesaj):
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


def yerel_konu_anlatimi(konu, seviye):
    konu = konu or "Bu konu"
    return (
        f"{konu} için hızlı anlatım:\n\n"
        f"{seviye_bilgisi(seviye)}\n"
        "1. Önce temel kavramları öğren.\n"
        "2. Sonra bu kavramların soru tiplerinde nasıl kullanıldığını gör.\n"
        "3. En çok karıştırdığın noktaları kısa notlara dönüştür.\n"
        "4. Ardından birkaç örnek soru çöz ve yanlışlarını incele.\n\n"
        "Mini örnek: Konu zor geliyorsa önce tanımı oku, sonra bir örneği adım adım çöz."
    )


def soru_verisini_hazirla(veri):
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


def yerel_hizli_soru_uret(konu):
    konu = konu or "Genel"
    konu_kucuk = konu.lower()

    if "matematik" in konu_kucuk or "denklem" in konu_kucuk or "yüzde" in konu_kucuk:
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

    if "fen" in konu_kucuk or "fotosentez" in konu_kucuk or "kuvvet" in konu_kucuk:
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


def api_ile_soru_uret(konu, seviye):
    konu = soru_konusunu_cikar(konu)
    if model is None:
        soru = yerel_hizli_soru_uret(konu)
        soru["kaynak"] = "Yerel"
        soru["konu"] = konu
        return soru

    prompt = f"""
Konu: {konu}
{seviye_bilgisi(seviye)}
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
        soru = soru_verisini_hazirla(json.loads(temiz_metin))
        soru["kaynak"] = "Gemini"
        soru["konu"] = konu
        return soru
    except Exception:
        soru = yerel_hizli_soru_uret(konu)
        soru["kaynak"] = "Yerel"
        soru["konu"] = konu
        return soru


def api_ile_konu_anlat(konu, seviye):
    konu = konu_adini_cikar(konu)
    if metin_model is None:
        return {"anlatim": yerel_konu_anlatimi(konu, seviye), "kaynak": "Yerel"}

    prompt = f"""
Konu: {konu}
{seviye_bilgisi(seviye)}
Öğrencinin bu konuda eksiği var. Türkçe, sade ve kısa anlat.
Format:
Kısa açıklama
Önemli noktalar
Mini örnek
Sık yapılan hata
"""
    try:
        response = metin_model.generate_content(prompt, request_options={"timeout": ANLATIM_TIMEOUT_SECONDS})
        anlatim = response.text.strip() or yerel_konu_anlatimi(konu, seviye)
        return {"anlatim": anlatim, "kaynak": "Gemini"}
    except Exception:
        return {"anlatim": yerel_konu_anlatimi(konu, seviye), "kaynak": "Yerel"}


def sonucu_kaydet(payload):
    verilen = str(payload.get("verilen") or "").strip().upper()[:1]
    cevap = str(payload.get("cevap") or "").strip().upper()[:1]
    dogru = bool(payload.get("dogru")) and verilen == cevap

    with DATA_LOCK:
        veri = verileri_yukle()
        istatistik = veri.setdefault("istatistik", {
            "puan": 0,
            "cozulen": 0,
            "dogru": 0,
            "yanlis": 0,
        })
        istatistik["cozulen"] = int(istatistik.get("cozulen", 0)) + 1

        if dogru:
            istatistik["dogru"] = int(istatistik.get("dogru", 0)) + 1
            istatistik["puan"] = int(istatistik.get("puan", 0)) + 10
        else:
            istatistik["yanlis"] = int(istatistik.get("yanlis", 0)) + 1
            veri.setdefault("yanlislar", []).append({
                "tarih": datetime.now().strftime("%d.%m.%Y %H:%M"),
                "konu": str(payload.get("konu") or "Genel").strip() or "Genel",
                "soru": str(payload.get("soru") or "").strip(),
                "siklar": payload.get("siklar") if isinstance(payload.get("siklar"), list) else [],
                "cevap": cevap,
                "verilen": verilen,
            })
            veri["yanlislar"] = veri["yanlislar"][-50:]

        verileri_kaydet(veri)
        return veri_yapisini_duzenle(veri)["istatistik"]


def yerel_ip_bul():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except Exception:
        try:
            return socket.gethostbyname(socket.gethostname())
        except Exception:
            return "127.0.0.1"


HTML = r"""<!doctype html>
<html lang="tr">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Akıllı Öğrenme Asistanı</title>
  <style>
    :root {
      color-scheme: dark;
      --bg: #101318;
      --surface: #171c23;
      --panel: #1f2630;
      --line: #303947;
      --text: #edf2f7;
      --muted: #a7b1bf;
      --blue: #5aa7ff;
      --green: #72d991;
      --amber: #f3bf53;
      --red: #ff6b6b;
    }

    * { box-sizing: border-box; }

    body {
      margin: 0;
      min-height: 100vh;
      font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      background: var(--bg);
      color: var(--text);
    }

    button, input, textarea, select {
      font: inherit;
    }

    .app {
      width: min(980px, 100%);
      margin: 0 auto;
      padding: 14px;
      padding-bottom: 92px;
    }

    header {
      display: flex;
      justify-content: space-between;
      gap: 12px;
      align-items: center;
      padding: 10px 2px 16px;
    }

    h1 {
      margin: 0;
      font-size: clamp(1.35rem, 6vw, 2rem);
      letter-spacing: 0;
    }

    .badge {
      display: inline-flex;
      align-items: center;
      min-height: 32px;
      padding: 0 10px;
      border: 1px solid var(--line);
      border-radius: 8px;
      color: var(--muted);
      background: var(--surface);
      white-space: nowrap;
      font-size: .84rem;
    }

    .tabs {
      position: fixed;
      left: 0;
      right: 0;
      bottom: 0;
      z-index: 10;
      display: grid;
      grid-template-columns: repeat(4, 1fr);
      gap: 8px;
      padding: 10px 14px 14px;
      background: rgba(16, 19, 24, .94);
      border-top: 1px solid var(--line);
      backdrop-filter: blur(12px);
    }

    .tabs button {
      min-height: 44px;
      border: 1px solid var(--line);
      border-radius: 8px;
      background: var(--surface);
      color: var(--muted);
      cursor: pointer;
    }

    .tabs button.active {
      color: var(--text);
      border-color: var(--blue);
      background: #1b314a;
    }

    main > section { display: none; }
    main > section.active { display: block; }

    .panel {
      border: 1px solid var(--line);
      border-radius: 8px;
      background: var(--surface);
      padding: 12px;
      margin-bottom: 12px;
    }

    .grid {
      display: grid;
      gap: 10px;
    }

    .stat-grid {
      display: grid;
      grid-template-columns: repeat(2, 1fr);
      gap: 10px;
    }

    .stat-card {
      min-height: 92px;
      border: 1px solid var(--line);
      border-radius: 8px;
      background: var(--panel);
      padding: 12px;
    }

    .stat-label {
      color: var(--muted);
      font-size: .84rem;
      font-weight: 700;
    }

    .stat-value {
      margin-top: 4px;
      font-size: 1.8rem;
      font-weight: 850;
      color: var(--green);
    }

    .row {
      display: flex;
      gap: 8px;
      align-items: center;
    }

    .row > * { min-width: 0; }
    .grow { flex: 1; }

    input, textarea, select {
      width: 100%;
      border: 1px solid var(--line);
      border-radius: 8px;
      background: #121720;
      color: var(--text);
      outline: none;
      padding: 12px;
    }

    textarea {
      min-height: 108px;
      resize: vertical;
    }

    input:focus, textarea:focus, select:focus {
      border-color: var(--blue);
    }

    .btn {
      min-height: 44px;
      border: 0;
      border-radius: 8px;
      padding: 0 14px;
      color: #071018;
      background: var(--blue);
      font-weight: 700;
      cursor: pointer;
    }

    .btn.secondary {
      color: var(--text);
      background: #2b3442;
      border: 1px solid var(--line);
    }

    .btn.danger {
      color: #fff;
      background: #a73939;
    }

    .segmented {
      display: grid;
      grid-template-columns: repeat(2, 1fr);
      gap: 6px;
      padding: 4px;
      border: 1px solid var(--line);
      border-radius: 8px;
      background: #121720;
    }

    .segmented button {
      min-height: 38px;
      border: 0;
      border-radius: 6px;
      background: transparent;
      color: var(--muted);
      cursor: pointer;
    }

    .segmented button.active {
      background: var(--panel);
      color: var(--text);
    }

    .learn-toolbar {
      align-items: start;
    }

    #learn > .learn-toolbar > .segmented,
    #learn > .learn-toolbar > .row,
    #chat {
      display: none;
    }

    .learn-layout {
      display: grid;
      gap: 12px;
    }

    .learn-card {
      display: grid;
      grid-template-rows: auto auto minmax(220px, 1fr) auto;
      gap: 10px;
      min-height: 520px;
    }

    .learn-head {
      display: flex;
      justify-content: space-between;
      gap: 12px;
      align-items: flex-start;
    }

    .quick-grid {
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 8px;
    }

    .quick-grid button {
      min-height: 38px;
      border: 1px solid var(--line);
      border-radius: 8px;
      background: #24303d;
      color: var(--text);
      padding: 0 10px;
      cursor: pointer;
      overflow-wrap: anywhere;
    }

    .chat {
      display: grid;
      gap: 10px;
    }

    .learn-chat {
      align-content: start;
      overflow: auto;
      max-height: 420px;
      padding-right: 2px;
    }

    .message {
      border: 1px solid var(--line);
      border-radius: 8px;
      background: var(--panel);
      padding: 12px;
      white-space: pre-wrap;
      line-height: 1.45;
    }

    .message.me {
      border-color: #365f89;
      background: #162638;
    }

    .meta {
      color: var(--muted);
      font-size: .85rem;
      margin-bottom: 5px;
    }

    .choices {
      display: grid;
      gap: 8px;
      margin-top: 10px;
    }

    .choice {
      min-height: 44px;
      border: 1px solid var(--line);
      border-radius: 8px;
      background: #121720;
      color: var(--text);
      text-align: left;
      padding: 10px 12px;
      cursor: pointer;
    }

    .choice.correct {
      border-color: var(--green);
      background: #153323;
    }

    .choice.wrong {
      border-color: var(--red);
      background: #351b1e;
    }

    .item {
      border: 1px solid var(--line);
      border-radius: 8px;
      background: var(--panel);
      padding: 12px;
      margin-bottom: 10px;
    }

    .item-head {
      display: flex;
      justify-content: space-between;
      gap: 10px;
      align-items: flex-start;
    }

    .item-title {
      font-weight: 800;
      overflow-wrap: anywhere;
    }

    .item-text {
      color: var(--muted);
      margin-top: 6px;
      overflow-wrap: anywhere;
      white-space: pre-wrap;
    }

    .tag {
      color: var(--amber);
      font-size: .84rem;
      white-space: nowrap;
    }

    .small-actions {
      display: flex;
      gap: 8px;
      margin-top: 10px;
      flex-wrap: wrap;
    }

    .small-actions button {
      min-height: 36px;
      border-radius: 8px;
      border: 1px solid var(--line);
      background: #29313d;
      color: var(--text);
      padding: 0 10px;
    }

    .progress {
      height: 10px;
      border-radius: 8px;
      background: #121720;
      border: 1px solid var(--line);
      overflow: hidden;
      margin-top: 8px;
    }

    .progress span {
      display: block;
      height: 100%;
      width: 0%;
      background: var(--green);
    }

    .task-row {
      display: grid;
      grid-template-columns: 28px 1fr auto;
      gap: 8px;
      align-items: center;
    }

    .task-row input {
      width: 22px;
      height: 22px;
      accent-color: var(--green);
    }

    .done .item-title {
      color: var(--muted);
      text-decoration: line-through;
    }

    .empty {
      color: var(--muted);
      padding: 16px 4px;
    }

    @media (min-width: 720px) {
      .app { padding-bottom: 20px; }
      .tabs {
        position: static;
        grid-template-columns: repeat(4, 140px);
        justify-content: start;
        padding: 0;
        margin-bottom: 12px;
        background: transparent;
        border: 0;
        backdrop-filter: none;
      }
      .desktop-cols {
        display: grid;
        grid-template-columns: minmax(0, 1fr) 320px;
        gap: 12px;
        align-items: start;
      }
      .learn-layout {
        grid-template-columns: repeat(2, minmax(0, 1fr));
        align-items: stretch;
      }
    }
  </style>
</head>
<body>
  <div class="app">
    <header>
      <div>
        <h1>Akıllı Öğrenme Asistanı</h1>
        <div class="meta" id="score">Puan: 0</div>
      </div>
      <div class="badge" id="apiBadge">Hazır</div>
    </header>

    <nav class="tabs" aria-label="Sekmeler">
      <button class="active" data-tab="dashboard">Özet</button>
      <button data-tab="learn">Öğren</button>
      <button data-tab="notes">Notlar</button>
      <button data-tab="tasks">Program</button>
    </nav>

    <main>
      <section id="dashboard" class="active">
        <div class="panel grid">
          <div>
            <div class="meta">Bugünkü öneri</div>
            <div class="item-title" id="studySuggestion">Kısa bir konu seçip başlayabilirsin.</div>
          </div>
          <div class="stat-grid">
            <div class="stat-card">
              <div class="stat-label">Puan</div>
              <div class="stat-value" id="statScore">0</div>
            </div>
            <div class="stat-card">
              <div class="stat-label">Çözülen</div>
              <div class="stat-value" id="statSolved">0</div>
            </div>
            <div class="stat-card">
              <div class="stat-label">Doğru</div>
              <div class="stat-value" id="statCorrect">0</div>
            </div>
            <div class="stat-card">
              <div class="stat-label">Yanlış</div>
              <div class="stat-value" id="statWrong">0</div>
            </div>
          </div>
          <div>
            <div class="meta" id="dashboardProgressText">Program ilerlemesi: %0</div>
            <div class="progress"><span id="dashboardProgress"></span></div>
          </div>
          <button class="btn" id="startStudyBtn">Çalışmaya Başla</button>
        </div>
        <div class="panel">
          <div class="item-head">
            <div>
              <div class="item-title">Yanlışlarım</div>
              <div class="meta">Yanlış yaptığın soruları tekrar çalış.</div>
            </div>
          </div>
          <div id="wrongList" style="margin-top:10px"></div>
        </div>
      </section>

      <section id="learn">
        <div class="panel grid learn-toolbar">
          <div class="segmented">
            <button class="active" data-mode="soru">Soru</button>
            <button data-mode="anlatim">Anlatım</button>
          </div>
          <div>
            <div class="item-title">Öğrenme Alanı</div>
            <div class="meta">Soru çözme ve konu anlatımı ayrı alanlarda ilerler.</div>
          </div>
          <select id="level">
            <option>Otomatik seviye</option>
            <option>Ana sınıfı</option>
            <option>İlkokul</option>
            <option>Ortaokul</option>
            <option>Lise</option>
            <option>Üniversite</option>
          </select>
          <div class="row">
            <input id="topic" class="grow" placeholder="Konu yaz...">
            <button class="btn" id="sendBtn">Gönder</button>
          </div>
        </div>
        <div class="chat" id="chat"></div>

        <div class="learn-layout">
          <article class="panel learn-card">
            <div class="learn-head">
              <div>
                <div class="item-title">Soru Çözme</div>
                <div class="meta">Konu yaz, yeni soru al; cevabı seçeneklere dokunarak ver.</div>
              </div>
              <button class="btn secondary" id="clearQuestionBtn" type="button">Temizle</button>
            </div>
            <div class="quick-grid">
              <button data-example-mode="soru" data-example="5. sınıf Fen kuvvet ve hareket soru sor">Fen: kuvvet</button>
              <button data-example-mode="soru" data-example="LGS Matematik yüzde problemleri soru sor">Matematik: yüzde</button>
              <button data-example-mode="soru" data-example="Üniversite veri yapıları soru sor">Veri yapıları</button>
              <button data-example-mode="soru" data-example="Türkçe paragraf anlamı soru sor">Türkçe: paragraf</button>
            </div>
            <div class="chat learn-chat" id="questionChat"></div>
            <div class="row">
              <input id="questionTopic" class="grow" placeholder="Soru konusu yaz...">
              <button class="btn" id="sendQuestionBtn">Soru Sor</button>
            </div>
          </article>

          <article class="panel learn-card">
            <div class="learn-head">
              <div>
                <div class="item-title">Konu Anlatımı</div>
                <div class="meta">Eksik olduğun konuyu yaz; kısa açıklama, önemli noktalar ve mini örnek al.</div>
              </div>
              <button class="btn secondary" id="clearExplainBtn" type="button">Temizle</button>
            </div>
            <div class="quick-grid">
              <button data-example-mode="anlatim" data-example="Ana sınıfı renkleri anlat">Renkleri anlat</button>
              <button data-example-mode="anlatim" data-example="LGS Fen fotosentezden eksiğim var bana anlat">Fen: fotosentez</button>
              <button data-example-mode="anlatim" data-example="Lise tarih inkılapları açıkla">Tarih: inkılaplar</button>
              <button data-example-mode="anlatim" data-example="Üniversite veri yapılarını özetle">Veri yapılarını özetle</button>
            </div>
            <div class="chat learn-chat" id="explainChat"></div>
            <div class="row">
              <input id="explainTopic" class="grow" placeholder="Anlatılacak konuyu yaz...">
              <button class="btn" id="sendExplainBtn">Anlat</button>
            </div>
          </article>
        </div>
      </section>

      <section id="notes">
        <div class="desktop-cols">
          <div class="panel grid">
            <input id="noteTitle" placeholder="Not başlığı">
            <select id="noteCategory"></select>
            <textarea id="noteBody" placeholder="Not içeriği"></textarea>
            <div class="row">
              <button class="btn grow" id="saveNoteBtn">Kaydet</button>
              <button class="btn secondary" id="clearNoteBtn">Temizle</button>
            </div>
          </div>
          <div>
            <input id="noteSearch" placeholder="Notlarda ara...">
            <div id="noteList" style="margin-top:10px"></div>
          </div>
        </div>
      </section>

      <section id="tasks">
        <div class="panel grid">
          <div class="row">
            <input id="taskText" class="grow" placeholder="Görev ekle...">
            <select id="taskPriority" style="max-width:130px">
              <option>Orta</option>
              <option>Yüksek</option>
              <option>Düşük</option>
            </select>
          </div>
          <button class="btn" id="addTaskBtn">Ekle</button>
          <div>
            <div class="meta" id="taskSummary">Bugün için görev yok.</div>
            <div class="progress"><span id="taskProgress"></span></div>
          </div>
        </div>
        <div id="taskList"></div>
      </section>
    </main>
  </div>

  <script>
    const $ = (selector) => document.querySelector(selector);
    const $$ = (selector) => Array.from(document.querySelectorAll(selector));
    const state = {
      mode: "soru",
      score: 0,
      question: null,
      lastExplainTopic: "",
      data: { notlar: [], program: [], istatistik: {}, yanlislar: [] },
      editNote: null
    };
    const categories = ["Genel", "Matematik", "Fen", "Türkçe", "Sosyal", "Yazılım", "İngilizce"];

    function escapeHtml(value) {
      return String(value ?? "").replace(/[&<>"']/g, ch => ({
        "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;"
      })[ch]);
    }

    async function api(path, options = {}) {
      const response = await fetch(path, {
        headers: { "Content-Type": "application/json" },
        ...options
      });
      const data = await response.json();
      if (!response.ok || data.ok === false) {
        throw new Error(data.error || "İşlem tamamlanamadı.");
      }
      return data;
    }

    function setBadge(text) {
      $("#apiBadge").textContent = text;
    }

    function chatTarget(mode) {
      if (mode === "anlatim" && $("#explainChat")) return $("#explainChat");
      if ($("#questionChat")) return $("#questionChat");
      return $("#chat");
    }

    function addMessage(modeOrOwner, ownerOrText, textOrExtra = "", extraHtml = "") {
      const hasMode = modeOrOwner === "soru" || modeOrOwner === "anlatim";
      const mode = hasMode ? modeOrOwner : "soru";
      const owner = hasMode ? ownerOrText : modeOrOwner;
      const text = hasMode ? textOrExtra : ownerOrText;
      const extra = hasMode ? extraHtml : textOrExtra;
      const div = document.createElement("div");
      div.className = "message" + (owner === "Sen" ? " me" : "");
      div.innerHTML = `<div class="meta">${escapeHtml(owner)}</div>${escapeHtml(text)}${extra}`;
      chatTarget(mode).prepend(div);
    }

    function studySuggestion() {
      const wrongs = state.data.yanlislar || [];
      const tasks = state.data.program || [];
      const pending = tasks.find(task => !task.tamamlandi);
      if (wrongs.length) {
        const konu = wrongs[wrongs.length - 1].konu || "son yanlış yaptığın konu";
        return `Öneri: Önce "${konu}" konusundaki yanlışını tekrar et, sonra aynı konudan yeni soru çöz.`;
      }
      if (pending) return `Öneri: Programdaki "${pending.gorev}" göreviyle başla.`;
      if ((state.data.notlar || []).length) return "Öneri: Kayıtlı notlarından kısa tekrar yapıp ardından soru çöz.";
      return "Öneri: Bugün kısa bir konu seç, önce anlatım al, sonra soru çöz.";
    }

    function renderDashboard() {
      const stats = state.data.istatistik || {};
      const tasks = state.data.program || [];
      const done = tasks.filter(task => task.tamamlandi).length;
      const total = tasks.length;
      const percent = total ? Math.round((done / total) * 100) : 0;

      state.score = Number(stats.puan || 0);
      $("#score").textContent = `Puan: ${state.score}`;
      $("#statScore").textContent = stats.puan || 0;
      $("#statSolved").textContent = stats.cozulen || 0;
      $("#statCorrect").textContent = stats.dogru || 0;
      $("#statWrong").textContent = stats.yanlis || 0;
      $("#studySuggestion").textContent = studySuggestion();
      $("#dashboardProgressText").textContent = `Program ilerlemesi: ${done}/${total} görev tamamlandı (%${percent})`;
      $("#dashboardProgress").style.width = `${percent}%`;
      renderWrongs();
    }

    function renderWrongs() {
      const list = $("#wrongList");
      const wrongs = state.data.yanlislar || [];
      if (!wrongs.length) {
        list.innerHTML = `<div class="empty">Henüz yanlış kaydın yok.</div>`;
        return;
      }

      list.innerHTML = wrongs
        .map((wrong, index) => ({ ...wrong, index }))
        .reverse()
        .map(wrong => `
          <div class="item">
            <div class="item-head">
              <div>
                <div class="item-title">${escapeHtml(wrong.konu || "Genel")}</div>
                <div class="tag">${escapeHtml(wrong.tarih || "")}</div>
              </div>
            </div>
            <div class="item-text">${escapeHtml(wrong.soru)}</div>
            <div class="meta">Senin cevabın: ${escapeHtml(wrong.verilen || "-")} · Doğru: ${escapeHtml(wrong.cevap || "-")}</div>
            <div class="small-actions">
              <button data-retry-topic="${escapeHtml(wrong.konu || "Genel")}">Tekrar Çöz</button>
              <button data-delete-wrong="${wrong.index}">Sil</button>
            </div>
          </div>
        `).join("");
    }

    function setMode(mode) {
      state.mode = mode;
      $$("[data-mode]").forEach(btn => btn.classList.toggle("active", btn.dataset.mode === mode));
    }

    function questionChoices(data) {
      return data.siklar.map((sik) =>
        `<button class="choice" data-answer="${escapeHtml(sik.charAt(0).toUpperCase())}">${escapeHtml(sik)}</button>`
      ).join("");
    }

    async function sendQuestion(topicOverride = "") {
      const input = $("#questionTopic");
      const topic = (topicOverride || input.value).trim();
      if (!topic) return;

      input.value = "";
      addMessage("soru", "Sen", topic);
      setBadge("Soru hazırlanıyor");

      try {
        const data = await api("/api/soru", {
          method: "POST",
          body: JSON.stringify({ konu: topic, seviye: $("#level").value })
        });
        state.question = data;
        addMessage(
          "soru",
          `Asistan · ${data.kaynak}`,
          data.soru,
          `<div class="choices" data-correct="${escapeHtml(data.cevap)}">${questionChoices(data)}</div>`
        );
        setBadge("Hazır");
      } catch (error) {
        addMessage("soru", "Sistem", error.message);
        setBadge("Hata");
      }
    }

    async function sendExplain(topicOverride = "") {
      const input = $("#explainTopic");
      const topic = (topicOverride || input.value).trim();
      if (!topic) return;

      input.value = "";
      const lower = topic.toLowerCase();
      if (["yeni", "evet", "devam"].includes(lower) && state.lastExplainTopic) {
        await sendQuestion(state.lastExplainTopic);
        return;
      }

      state.lastExplainTopic = topic;
      addMessage("anlatim", "Sen", topic);
      setBadge("Anlatım hazırlanıyor");

      try {
        const data = await api("/api/anlatim", {
          method: "POST",
          body: JSON.stringify({ konu: topic, seviye: $("#level").value })
        });
        addMessage("anlatim", `Asistan · ${data.kaynak}`, data.anlatim);
        setBadge("Hazır");
      } catch (error) {
        addMessage("anlatim", "Sistem", error.message);
        setBadge("Hata");
      }
    }

    function clearQuestionChat() {
      $("#questionChat").innerHTML = "";
      state.question = null;
      addMessage("soru", "Asistan", "Soru alanı temizlendi. Yeni bir konu yazabilirsin.");
    }

    function clearExplainChat() {
      $("#explainChat").innerHTML = "";
      state.lastExplainTopic = "";
      addMessage("anlatim", "Asistan", "Anlatım alanı temizlendi. Yeni bir konu yazabilirsin.");
    }

    function answerQuestion(button) {
      if (button.disabled) return;

      const selected = button.dataset.answer;
      const choiceBox = button.closest(".choices");
      const correct = choiceBox.dataset.correct;
      const choices = choiceBox.querySelectorAll(".choice");
      choices.forEach(choice => {
        choice.disabled = true;
        if (choice.dataset.answer === correct) choice.classList.add("correct");
      });

      if (selected === correct) {
        addMessage("soru", "Asistan", "Doğru cevap. +10 puan");
      } else {
        button.classList.add("wrong");
        addMessage("soru", "Asistan", `Yanlış cevap. Doğru şık: ${correct}`);
      }

      api("/api/sonuc", {
        method: "POST",
        body: JSON.stringify({
          ...(state.question || {}),
          verilen: selected,
          dogru: selected === correct
        })
      }).then(loadData).catch(error => addMessage("soru", "Sistem", error.message));
    }

    async function loadData() {
      state.data = await api("/api/veriler");
      renderDashboard();
      renderNotes();
      renderTasks();
    }

    function renderNotes() {
      const list = $("#noteList");
      const query = $("#noteSearch").value.trim().toLowerCase();
      const notes = state.data.notlar
        .map((note, index) => ({ ...note, index }))
        .filter(note => !query || `${note.baslik} ${note.icerik} ${note.kategori}`.toLowerCase().includes(query));

      if (!notes.length) {
        list.innerHTML = `<div class="empty">Not yok.</div>`;
        return;
      }

      list.innerHTML = notes.map(note => `
        <div class="item">
          <div class="item-head">
            <div>
              <div class="item-title">${escapeHtml(note.baslik)}</div>
              <div class="tag">${escapeHtml(note.kategori)}</div>
            </div>
          </div>
          <div class="item-text">${escapeHtml(note.icerik)}</div>
          <div class="small-actions">
            <button data-edit-note="${note.index}">Düzenle</button>
            <button data-delete-note="${note.index}">Sil</button>
          </div>
        </div>
      `).join("");
    }

    function clearNoteForm() {
      state.editNote = null;
      $("#noteTitle").value = "";
      $("#noteBody").value = "";
      $("#noteCategory").value = "Genel";
      $("#saveNoteBtn").textContent = "Kaydet";
    }

    async function saveNote() {
      const payload = {
        baslik: $("#noteTitle").value.trim(),
        icerik: $("#noteBody").value.trim(),
        kategori: $("#noteCategory").value
      };
      if (!payload.baslik || !payload.icerik) return;

      if (state.editNote === null) {
        await api("/api/notlar", { method: "POST", body: JSON.stringify(payload) });
      } else {
        await api(`/api/notlar/${state.editNote}`, { method: "PUT", body: JSON.stringify(payload) });
      }
      clearNoteForm();
      await loadData();
    }

    function editNote(index) {
      const note = state.data.notlar[index];
      if (!note) return;
      state.editNote = index;
      $("#noteTitle").value = note.baslik;
      $("#noteBody").value = note.icerik;
      $("#noteCategory").value = note.kategori;
      $("#saveNoteBtn").textContent = "Güncelle";
      window.scrollTo({ top: 0, behavior: "smooth" });
    }

    async function deleteNote(index) {
      await api(`/api/notlar/${index}`, { method: "DELETE" });
      clearNoteForm();
      await loadData();
    }

    function renderTasks() {
      const tasks = state.data.program;
      const total = tasks.length;
      const done = tasks.filter(task => task.tamamlandi).length;
      const percent = total ? Math.round((done / total) * 100) : 0;

      $("#taskSummary").textContent = total ? `${total} görev var. ${done} tamamlandı. İlerleme: %${percent}` : "Bugün için görev yok.";
      $("#taskProgress").style.width = `${percent}%`;

      if (!tasks.length) {
        $("#taskList").innerHTML = `<div class="empty">Görev yok.</div>`;
        return;
      }

      $("#taskList").innerHTML = tasks.map((task, index) => `
        <div class="item ${task.tamamlandi ? "done" : ""}">
          <div class="task-row">
            <input type="checkbox" data-toggle-task="${index}" ${task.tamamlandi ? "checked" : ""}>
            <div>
              <div class="item-title">${escapeHtml(task.gorev)}</div>
              <div class="tag">${escapeHtml(task.oncelik)}</div>
            </div>
            <button class="btn danger" data-delete-task="${index}">Sil</button>
          </div>
        </div>
      `).join("");
    }

    async function addTask() {
      const payload = {
        gorev: $("#taskText").value.trim(),
        oncelik: $("#taskPriority").value
      };
      if (!payload.gorev) return;
      await api("/api/program", { method: "POST", body: JSON.stringify(payload) });
      $("#taskText").value = "";
      $("#taskPriority").value = "Orta";
      await loadData();
    }

    async function toggleTask(index) {
      await api(`/api/program/${index}`, { method: "PATCH" });
      await loadData();
    }

    async function deleteTask(index) {
      await api(`/api/program/${index}`, { method: "DELETE" });
      await loadData();
    }

    async function deleteWrong(index) {
      await api(`/api/yanlislar/${index}`, { method: "DELETE" });
      await loadData();
    }

    function retryTopic(topic) {
      switchTab("learn");
      $("#questionTopic").value = topic || "";
      $("#questionTopic").focus();
    }

    function switchTab(tab) {
      $$("[data-tab]").forEach(btn => btn.classList.toggle("active", btn.dataset.tab === tab));
      $$("main > section").forEach(section => section.classList.toggle("active", section.id === tab));
    }

    async function init() {
      $("#noteCategory").innerHTML = categories.map(cat => `<option>${cat}</option>`).join("");

      $$("[data-tab]").forEach(btn => btn.addEventListener("click", () => switchTab(btn.dataset.tab)));
      $$("[data-mode]").forEach(btn => btn.addEventListener("click", () => setMode(btn.dataset.mode)));
      $("#questionChat").addEventListener("click", event => { if (event.target.matches(".choice")) answerQuestion(event.target); });
      $("#sendQuestionBtn").addEventListener("click", () => sendQuestion());
      $("#questionTopic").addEventListener("keydown", event => { if (event.key === "Enter") sendQuestion(); });
      $("#questionChat").addEventListener("click", event => { if (event.target.matches(".choice")) answerQuestion(event.target); });
      $("#sendExplainBtn").addEventListener("click", () => sendExplain());
      $("#explainTopic").addEventListener("keydown", event => { if (event.key === "Enter") sendExplain(); });
      $("#clearQuestionBtn").addEventListener("click", clearQuestionChat);
      $("#clearExplainBtn").addEventListener("click", clearExplainChat);
      $$("[data-example-mode]").forEach(btn => {
        btn.addEventListener("click", () => {
          if (btn.dataset.exampleMode === "anlatim") {
            sendExplain(btn.dataset.example || "");
          } else {
            sendQuestion(btn.dataset.example || "");
          }
        });
      });
      $("#saveNoteBtn").addEventListener("click", saveNote);
      $("#clearNoteBtn").addEventListener("click", clearNoteForm);
      $("#noteSearch").addEventListener("input", renderNotes);
      $("#addTaskBtn").addEventListener("click", addTask);
      $("#taskText").addEventListener("keydown", event => { if (event.key === "Enter") addTask(); });
      $("#startStudyBtn").addEventListener("click", () => switchTab("learn"));

      document.body.addEventListener("click", event => {
        const edit = event.target.dataset.editNote;
        const delNote = event.target.dataset.deleteNote;
        const delTask = event.target.dataset.deleteTask;
        const delWrong = event.target.dataset.deleteWrong;
        const retry = event.target.dataset.retryTopic;
        if (edit !== undefined) editNote(Number(edit));
        if (delNote !== undefined) deleteNote(Number(delNote));
        if (delTask !== undefined) deleteTask(Number(delTask));
        if (delWrong !== undefined) deleteWrong(Number(delWrong));
        if (retry !== undefined) retryTopic(retry);
      });

      document.body.addEventListener("change", event => {
        const toggle = event.target.dataset.toggleTask;
        if (toggle !== undefined) toggleTask(Number(toggle));
      });

      try {
        const durum = await api("/api/durum");
        setBadge(durum.api_hazir ? "Gemini hazır" : "Yerel mod");
        await loadData();
        addMessage("soru", "Asistan", "Hazır. Soru çözmek için konu yazabilir veya örneklerden birini seçebilirsin.");
        addMessage("anlatim", "Asistan", "Hazır. Anlatım almak için bir konu yazabilir veya örneklerden birini seçebilirsin.");
      } catch (error) {
        setBadge("Yerel mod");
      }
    }

    init();
  </script>
</body>
</html>
"""


class WebAsistanHandler(BaseHTTPRequestHandler):
    server_version = "WebAsistan/1.0"

    def log_message(self, format, *args):
        return

    def send_text(self, text, content_type="text/html; charset=utf-8", status=200):
        body = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        uzunluk = int(self.headers.get("Content-Length", "0") or "0")
        if uzunluk <= 0:
            return {}
        veri = self.rfile.read(uzunluk).decode("utf-8")
        return json.loads(veri or "{}")

    def not_found(self):
        self.send_json({"ok": False, "error": "Adres bulunamadı."}, status=404)

    def fail(self, mesaj, status=400):
        self.send_json({"ok": False, "error": mesaj}, status=status)

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/":
            self.send_text(HTML)
            return
        if path == "/api/durum":
            self.send_json({
                "ok": True,
                "api_hazir": model is not None and metin_model is not None,
                "model": MODEL_NAME,
                "yerel_ip": yerel_ip_bul(),
                "api_hatasi": str(api_baslatma_hatasi or ""),
            })
            return
        if path == "/api/veriler":
            with DATA_LOCK:
                self.send_json({"ok": True, **verileri_yukle()})
            return
        self.not_found()

    def do_POST(self):
        path = urlparse(self.path).path
        try:
            payload = self.read_json()

            if path == "/api/soru":
                konu = str(payload.get("konu") or "").strip()
                seviye = str(payload.get("seviye") or "Otomatik seviye").strip()
                if not konu:
                    self.fail("Konu boş olamaz.")
                    return
                self.send_json({"ok": True, **api_ile_soru_uret(konu, seviye)})
                return

            if path == "/api/anlatim":
                konu = str(payload.get("konu") or "").strip()
                seviye = str(payload.get("seviye") or "Otomatik seviye").strip()
                if not konu:
                    self.fail("Konu boş olamaz.")
                    return
                self.send_json({"ok": True, **api_ile_konu_anlat(konu, seviye)})
                return

            if path == "/api/sonuc":
                istatistik = sonucu_kaydet(payload)
                self.send_json({"ok": True, "istatistik": istatistik})
                return

            if path == "/api/notlar":
                baslik = str(payload.get("baslik") or "").strip()
                icerik = str(payload.get("icerik") or "").strip()
                kategori = str(payload.get("kategori") or "Genel").strip()
                if not baslik or not icerik:
                    self.fail("Başlık ve içerik gerekli.")
                    return
                if kategori not in NOT_KATEGORILERI:
                    kategori = "Genel"
                with DATA_LOCK:
                    veri = verileri_yukle()
                    veri["notlar"].append({"baslik": baslik, "icerik": icerik, "kategori": kategori})
                    verileri_kaydet(veri)
                self.send_json({"ok": True})
                return

            if path == "/api/program":
                gorev = str(payload.get("gorev") or "").strip()
                oncelik = str(payload.get("oncelik") or "Orta").strip()
                if not gorev:
                    self.fail("Görev boş olamaz.")
                    return
                if oncelik not in GOREV_ONCELIKLERI:
                    oncelik = "Orta"
                with DATA_LOCK:
                    veri = verileri_yukle()
                    veri["program"].append({"gorev": gorev, "oncelik": oncelik, "tamamlandi": False})
                    verileri_kaydet(veri)
                self.send_json({"ok": True})
                return

            self.not_found()
        except Exception as e:
            self.fail(str(e), status=500)

    def do_PUT(self):
        path = urlparse(self.path).path
        try:
            match = re.fullmatch(r"/api/notlar/(\d+)", path)
            if not match:
                self.not_found()
                return

            idx = int(match.group(1))
            payload = self.read_json()
            baslik = str(payload.get("baslik") or "").strip()
            icerik = str(payload.get("icerik") or "").strip()
            kategori = str(payload.get("kategori") or "Genel").strip()
            if not baslik or not icerik:
                self.fail("Başlık ve içerik gerekli.")
                return
            if kategori not in NOT_KATEGORILERI:
                kategori = "Genel"

            with DATA_LOCK:
                veri = verileri_yukle()
                if not 0 <= idx < len(veri["notlar"]):
                    self.fail("Not bulunamadı.", status=404)
                    return
                veri["notlar"][idx] = {"baslik": baslik, "icerik": icerik, "kategori": kategori}
                verileri_kaydet(veri)
            self.send_json({"ok": True})
        except Exception as e:
            self.fail(str(e), status=500)

    def do_PATCH(self):
        path = urlparse(self.path).path
        try:
            match = re.fullmatch(r"/api/program/(\d+)", path)
            if not match:
                self.not_found()
                return

            idx = int(match.group(1))
            with DATA_LOCK:
                veri = verileri_yukle()
                if not 0 <= idx < len(veri["program"]):
                    self.fail("Görev bulunamadı.", status=404)
                    return
                veri["program"][idx]["tamamlandi"] = not bool(veri["program"][idx].get("tamamlandi", False))
                verileri_kaydet(veri)
            self.send_json({"ok": True})
        except Exception as e:
            self.fail(str(e), status=500)

    def do_DELETE(self):
        path = urlparse(self.path).path
        try:
            not_match = re.fullmatch(r"/api/notlar/(\d+)", path)
            program_match = re.fullmatch(r"/api/program/(\d+)", path)
            yanlis_match = re.fullmatch(r"/api/yanlislar/(\d+)", path)

            with DATA_LOCK:
                veri = verileri_yukle()
                if not_match:
                    idx = int(not_match.group(1))
                    if not 0 <= idx < len(veri["notlar"]):
                        self.fail("Not bulunamadı.", status=404)
                        return
                    veri["notlar"].pop(idx)
                    verileri_kaydet(veri)
                    self.send_json({"ok": True})
                    return

                if program_match:
                    idx = int(program_match.group(1))
                    if not 0 <= idx < len(veri["program"]):
                        self.fail("Görev bulunamadı.", status=404)
                        return
                    veri["program"].pop(idx)
                    verileri_kaydet(veri)
                    self.send_json({"ok": True})
                    return

                if yanlis_match:
                    idx = int(yanlis_match.group(1))
                    if not 0 <= idx < len(veri["yanlislar"]):
                        self.fail("Yanlış kaydı bulunamadı.", status=404)
                        return
                    veri["yanlislar"].pop(idx)
                    verileri_kaydet(veri)
                    self.send_json({"ok": True})
                    return

            self.not_found()
        except Exception as e:
            self.fail(str(e), status=500)


def main():
    parser = argparse.ArgumentParser(description="Akıllı Öğrenme Asistanı web sürümü")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", default=5000, type=int)
    args = parser.parse_args()

    api_modellerini_baslat()
    server = ThreadingHTTPServer((args.host, args.port), WebAsistanHandler)
    ip = yerel_ip_bul()

    print("Akıllı Öğrenme Asistanı web sürümü çalışıyor.")
    print(f"Bilgisayardan: http://127.0.0.1:{args.port}")
    print(f"Telefondan:    http://{ip}:{args.port}")
    print("Telefon ve bilgisayar aynı Wi-Fi ağına bağlı olmalı.")
    print("Kapatmak için bu pencerede Ctrl+C kullan.")
    server.serve_forever()


if __name__ == "__main__":
    main()
