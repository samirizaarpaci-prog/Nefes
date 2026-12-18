# Nefes

Ses teknikleri için egzersiz uygulaması. SRA Atölye.

- **Egzersizler** sekmesi: üstte *Egzersizlerim*, altta *Tüm Egzersizler*. Bir egzersizin yanındaki **Ekle**'ye basınca
  Egzersizlerim'e geçer ve **Ekli** yazar. Kutuya dokununca yapılışı anlatan pencere açılır; **Başla** için egzersizin eklenmiş olması gerekir.
- Egzersizler: Nefes Uzatma ve Ses Gürlüğü, Diyafram Nefesi, Patlak Lastik, 4-7-8, 4 Köşe (1.0.6'ya kadar adı 5-5-5'ti;
  5 sn diyafram nefesi al, 5 sn tut, 5 sn ver, 5 sn nefes almadan bekle).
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
- **Hesabım** (isteğe bağlı üyelik, 1.0.6): Ayarlar'ın en üstündeki hesap satırından açılır. SRA Atölye hesabıyla
  **Giriş yap** ya da **Üye ol**; Bilgi Odası ve Hareket ile aynı hesap (aynı Firebase projesi). Ayrıntılar aşağıda.
- Egzersiz kayıtları yalnızca telefonda tutulur ve hesaba bağlı değildir; internet yalnızca isteğe bağlı üyelik için kullanılır.
- **Yenilikler**: güncellemeden sonra bir kez gösterilir; Ayarlar → Hakkında → **Yenilikler** ile yeniden açılır.
  Yeni sürümde `index.html` içindeki `YENILIKLER` listesinin başına bir kayıt eklenir.

## Hesap (isteğe bağlı üyelik)

Bilgi Odası'ndaki sistemin aynısı (Bilgi-Odasi deposundaki `src/account.js` ve `memberSync`'ten uyarlandı):

- Aynı Firebase projesi (`bilgi-odasi`) ve aynı API anahtarı (Bilgi-Odasi deposundaki `firebase-config.json`). Bilgi Odası'na
  ya da Hareket'e kayıtlı biri Nefes'e aynı e-posta ve şifreyle girer; Nefes'te açılan hesap onlarda da geçer.
- Firebase Authentication kütüphanesiz (REST) kullanılır: üye olma (önce doğum ayı ve yılı sorulur, yalnızca o anda telefonda
  kullanılır; 18 yaşından küçükler "Velim izin verdi"yi açar), giriş, oturumu yenileme, Türkçe e-posta doğrulama ve şifre
  yenileme e-postası, adı ve şifreyi değiştirme, çıkış, hesap silme (şifre yeniden sorulur).
- **Üye No**: `SHA-256('bilgi-odasi-uye:' + uid)`, ilk 40 bit, 8 harf Crockford base32, `XXXX-XXXX`. Sunucuya yazılmaz;
  aynı kişinin bütün uygulamalarda aynı numarası olur. Hesabım'ın en altında küçük yazıyla durur, dokununca kopyalanır.
- **Üye kaydı** (yöneticinin Bilgi Odası'ndaki "Üyeler" listesi için): `users/{uid}` belgesine Bilgi Odası'yla aynı alanlar
  yazılır: `name`, `email`, `names` (en çok 5 eski ad), `since` (hesabın açıldığı gün), `last` (son açılış günü), `updatedAt`
  (sunucu saati). Günde en çok bir kez; giriş yapınca ve ad değişince hemen. Yazmadan önce kendi kaydı okunur, eski ad listeye eklenir.
- Hesap silinince giriş hesabı ve `users/{uid}` kaydı (Bilgi Odası'ndaki gibi `stats/{uid}` ve `interest/{uid}` de) silinir.
  Egzersiz kayıtları telefonda kalır.
- **Firestore kuralları:** Nefes'in kendine ait bir koleksiyonu yok; yalnızca `users/{uid}` kullanılır ve onun kuralı zaten var.
  Bu yüzden Nefes için kurallara (Bilgi-Odasi deposundaki ortak `firestore.rules`) bir şey eklenmedi; Firebase konsoluna bir şey
  yapıştırmaya gerek yok. Nefes'e ileride sunucuda veri gerekirse kural o dosyanın en güncel hâline eklenir.
- Sayfa, üyelik istekleri için `https://appassets.androidplatform.net/` adresinden açılır (dosyalar yine telefonun içinden gelir).
  1.0.5 ve öncesi `file://` adresinden açıldığı için eski kayıt ilk açılışta bir kez okunup yeni adrese taşınır (`MainActivity.eskiKayitAl`).
- Gizlilik politikası ve hesap silme sayfası: https://samirizaarpaci-prog.github.io/nefes/gizlilik.html ve
  https://samirizaarpaci-prog.github.io/nefes/hesap-silme.html. Asıl kaynakları bu depodaki `site/nefes/` klasörü;
  değişiklik orada yapılıp samirizaarpaci-prog.github.io deposundaki `nefes/` klasörüne kopyalanır.

## Telefona kurmak

1. Deponun **Releases** sayfasını aç.
2. En üstteki **Nefes-1.0.N.apk** dosyasını indirip aç.
3. "Bilinmeyen uygulamalar" uyarısı çıkarsa bu kaynağa izin ver ve **Yükle**'ye bas.

Yeni sürüm eskisinin üstüne kurulur; kayıtların silinmez.

## Yeni egzersiz eklemek

Uygulamanın kendisi tek bir sayfadır: `app/src/main/assets/index.html`. Egzersizler bu dosyadaki
`EGZERSIZLER` listesinde durur. Yeni bir egzersiz için listeye bir kayıt eklemek yeter: adı, günde kaç tur yapılacağı,
adımları (nefes al / tut / ver / nefes almadan bekle: `al`, `tut`, `ver`, `bekle` ve süreleri; süresiz adım için `serbest: true`)
ve yapılış yazısı. Bir egzersizin adı değişse de kimliği (`id`) değiştirilmez; turlar, alev ve hatırlatma ona bağlıdır.

## Derleme

`main` dalına her yüklemede GitHub, APK'yı kendiliğinden derler ve Releases sayfasına koyar (Actions → Android APK).
Derleme hata verirse kaydı Issues'a yazılır.

Sayfa denemesi: `python3 test/ekran_test.py /tmp/nefes-ekran` (Playwright ile telefon boyutunda açar, saati ileri sararak turları dener;
üyelik akışlarını Bilgi Odası'nın denemelerinden uyarlanan sahte bir Firebase'le, `users/` kuralının denetimiyle dener).

## Yenilikler

- **1.0.7** — 5-5-5'in adı **4 Köşe** oldu ve yapılışı düzeltildi: 5 sn diyafram nefesi al, 5 sn tut, 5 sn ver,
  5 sn nefes almadan bekle (yeni adım türü `bekle`: daire boş kalır, rengi ayrı). Eski turlar ve alev yerinde.
- **1.0.6** — Hesabım: isteğe bağlı SRA Atölye hesabı (Bilgi Odası ve Hareket ile ortak), Üye No, yöneticinin üye listesi için üye
  kaydı, uygulamanın içinden hesap silme; uygulama içinde Yenilikler; gizlilik politikası ve hesap silme sayfası.
- **1.0.5** — Merdiven sekmesi.
- **1.0.4** — Yeni egzersizler: Diyafram Nefesi, Patlak Lastik, 4-7-8, 5-5-5; aynı saatteki hatırlatmalar tek bildirimde.
- **1.0.3** — Sesle başlat ("Başla").
- **1.0.2** — Turu geri al.
- **1.0.1** — İlk sürüm.
