# Akilli Ogrenme Asistani

Python ve CustomTkinter ile hazirlanmis masaustu ogrenme asistani.

## Ozellikler

- Konuya gore soru sorma ve cevap kontrolu
- Konu anlatimi modu
- Ders notlari ekleme, arama, okuma, duzenleme ve silme
- Gunluk program ve ilerleme takibi
- Ozet paneli ile puan, dogru/yanlis ve program durumu
- Yanlis cevap arsivi ve ayni konudan tekrar calisma
- Gemini API anahtari yoksa yerel yedek soru/anlatim ile calisma
- Telefon tarayicisindan acilabilen web surumu

## Kurulum

Bilgisayarda Python 3 kurulu olmalidir.

Windows'ta kolay kurulum icin:

```bat
kurulum.bat
```

Alternatif olarak terminalden:

```bash
pip install -r requirements.txt
```

## Calistirma

Windows'ta cift tiklayarak acmak icin:

```bat
baslat.bat
```

Terminalden calistirmak icin:

```bash
python asistan.py
```

## Telefonda calistirma

Telefon ve bilgisayar ayni Wi-Fi agina bagli olmalidir.

Windows'ta web surumunu baslatmak icin:

```bat
baslat_web.bat
```

Acik kalan siyah pencerede telefondan girilecek adres gorunur. Ornek:

```text
http://192.168.1.25:5000
```

Telefonun tarayicisina bu adres yazilinca mobil arayuz acilir.

## Masaustu kisayolu

Proje klasorundeki su dosyaya cift tiklayarak masaustune kisayol eklenebilir:

```bat
masaustu_kisayolu_olustur.bat
```

## Gemini API anahtari

Uygulama API anahtari olmadan da acilir ve yerel yedek cevaplarla calisir. Daha cesitli yapay zeka yanitlari icin Windows PowerShell'de:

```powershell
setx GEMINI_API_KEY "API_ANAHTARIN"
```

Komuttan sonra VS Code veya terminal yeniden acilmalidir.

## Not

Kullanici notlari ve gunluk program bilgileri `ogrenci_verileri_final.json` dosyasina kaydedilir. Bu dosya `.gitignore` icinde tutuldugu icin GitHub'a kisisel veri yuklenmez.
