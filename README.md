# Nefes

Ses teknikleri için egzersiz uygulaması. SRA Atölye.

- **Egzersizler** sekmesi: üstte *Egzersizlerim*, altta *Tüm Egzersizler*. Bir egzersizin yanındaki **Ekle**'ye basınca
  Egzersizlerim'e geçer ve **Ekli** yazar. Kutuya dokununca yapılışı anlatan pencere açılır; **Başla** için egzersizin eklenmiş olması gerekir.
- Egzersizler: Nefes Uzatma ve Ses Gürlüğü, Diyafram Nefesi, Patlak Lastik, 4-7-8, 5-5-5.
- Egzersiz ekranında daireye ya da **Başla**'ya basınca adımlar sırayla çalışır; süre dolan adım kendiliğinden bir sonrakine geçer.
  Süresi olmayan (serbest) adımlarda sayaç ileri sayar; adım bitince daireye ya da **Sonraki adım**/**Bitti**'ye dokunulur.
  Patlak Lastik'te tıslama, Diyafram Nefesi'nde verme süresi kaydedilir; en uzunu rekor olur.
- Günlük tur hedefi her egzersizin ekranından değiştirilir (geçmiş günlerin hedefi aynı kalır).
- **Merdiven** sekmesi: haftalara göre egzersizler. Hafta kutusuna dokununca aşağı açılır, o haftanın egzersizleri numaralı sırayla görünür.
  Yeni hafta `index.html` içindeki `MERDIVEN` listesine eklenir.
  Yanlış sayılan bir tur, egzersiz ekranındaki **Turu geri al** ile silinir (hemen ardından **Vazgeç** ile geri getirilebilir).
  **Sesle başlat** açıksa egzersiz ekranındayken “Başla” demek yeter. Mikrofon yalnızca o ekranda ve tur başlamadan önce dinler;
  tanımayı telefonun ses tanıma hizmeti yapar (Türkçe çevrimdışı paketi yüklü değilse internet gerekebilir).
- **Alev**: o egzersizin günlük hedefinin (ör. günde 10 tur) art arda kaç gün tamamlandığını gösterir.
- **Günlük bildirim**: her egzersizin bildirim saati egzersizin içinden (zil düğmesi) ayarlanır. O günün turları bittiyse bildirim gelmez.
  Aynı saatteki egzersizlerin hatırlatması tek bildirimde gelir.
- **Görünüm**: Ayarlar'dan *Gündüz* (beyaz) ya da *Gece* (siyah). Arka plandaki desen küçük beşgenlerden (Kahire döşemesi) oluşur.
- Kayıtlar yalnızca telefonda tutulur; uygulamanın internet izni yoktur.

## Telefona kurmak

1. Deponun **Releases** sayfasını aç.
2. En üstteki **Nefes-1.0.N.apk** dosyasını indirip aç.
3. "Bilinmeyen uygulamalar" uyarısı çıkarsa bu kaynağa izin ver ve **Yükle**'ye bas.

Yeni sürüm eskisinin üstüne kurulur; kayıtların silinmez.

## Yeni egzersiz eklemek

Uygulamanın kendisi tek bir sayfadır: `app/src/main/assets/index.html`. Egzersizler bu dosyadaki
`EGZERSIZLER` listesinde durur. Yeni bir egzersiz için listeye bir kayıt eklemek yeter: adı, günde kaç tur yapılacağı,
adımları (nefes al / tut / ver ve süreleri; süresiz adım için `serbest: true`) ve yapılış yazısı.

## Derleme

`main` dalına her yüklemede GitHub, APK'yı kendiliğinden derler ve Releases sayfasına koyar (Actions → Android APK).
Derleme hata verirse kaydı Issues'a yazılır.

Sayfa denemesi: `python3 test/ekran_test.py /tmp/nefes-ekran` (Playwright ile telefon boyutunda açar, saati ileri sararak turları dener).
