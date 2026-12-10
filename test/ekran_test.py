"""Nefes uygulama sayfasının uçtan uca denemesi.

Kullanım: python3 test/ekran_test.py [ekran_goruntusu_klasoru]
Sayfayı telefon boyutunda açar, sahte bir telefon köprüsü (NefesAndroid) takar,
saati elle ilerleterek turları çalıştırır ve her adımda ekran görüntüsü alır.
"""
import datetime
import functools
import http.server
import json
import os
import socketserver
import sys
import threading

from playwright.sync_api import sync_playwright

KOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'app', 'src', 'main', 'assets')
CIKTI = sys.argv[1] if len(sys.argv) > 1 else '/tmp/nefes-ekran'
os.makedirs(CIKTI, exist_ok=True)
PORT = 8861

SAHTE_KOPRU = """
window.__kopru = [];
window.__izin = 'kapali';
window.__kesin = false;
window.NefesAndroid = {
  hatirlaticilar(j) { window.__kopru.push(['hatirlaticilar', JSON.parse(j)]); },
  bildirimIzni() { return window.__izin; },
  bildirimIzniIste() { window.__kopru.push(['bildirimIzniIste']); setTimeout(() => { window.__izin = 'acik'; window.nefesIzin(true); }, 30); },
  bildirimAyarlari() { window.__kopru.push(['bildirimAyarlari']); },
  kesinAlarm() { return window.__kesin; },
  kesinAlarmAyari() { window.__kopru.push(['kesinAlarmAyari']); },
  ekranAcik(a) { window.__kopru.push(['ekranAcik', a]); },
  titret(d) { window.__kopru.push(['titret', d]); },
  tema(t) { window.__kopru.push(['tema', t]); },
  surum() { return '1.0.1'; },
  dinle(b) {
    window.__kopru.push(['dinle', b]);
    if (b) setTimeout(() => window.nefesDinleme(window.__mikIzin === 'acik' ? 'dinliyor' : 'izin-yok'), 20);
    else setTimeout(() => window.nefesDinleme('durdu'), 5);
  },
  mikrofonIzni() { return window.__mikIzin; },
  mikrofonIzniIste() {
    window.__kopru.push(['mikrofonIzniIste']);
    setTimeout(() => { if (window.__mikVer) window.__mikIzin = 'acik'; window.nefesMikrofonIzin(window.__mikIzin === 'acik'); }, 30);
  },
};
window.__mikIzin = 'kapali';
window.__mikVer = true;
"""

hatalar = []
kontroller = []


def kontrol(ad, kosul, ayrinti=''):
    kontroller.append((ad, bool(kosul)))
    print(('  TAMAM ' if kosul else '  HATA  ') + ad + (('  → ' + str(ayrinti)) if not kosul and ayrinti != '' else ''))


def sunucu():
    class Sessiz(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass
    isleyici = functools.partial(Sessiz, directory=KOK)
    isleyici.log_message = lambda *a, **k: None
    socketserver.TCPServer.allow_reuse_address = True
    s = socketserver.TCPServer(('127.0.0.1', PORT), isleyici)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s


def son_hatirlatici(sayfa):
    return sayfa.evaluate("(() => { const l = window.__kopru.filter(x => x[0] === 'hatirlaticilar'); return l.length ? l[l.length - 1][1] : null; })()")


def main():
    srv = sunucu()
    with sync_playwright() as p:
        tarayici = p.chromium.launch()
        baglam = tarayici.new_context(viewport={'width': 390, 'height': 844}, device_scale_factor=2, is_mobile=True,
                                      has_touch=True, locale='tr-TR', timezone_id='Europe/Istanbul')
        baglam.add_init_script(SAHTE_KOPRU)
        sayfa = baglam.new_page()
        sayfa.on('pageerror', lambda e: hatalar.append('pageerror: ' + str(e)))
        sayfa.on('console', lambda m: hatalar.append('console: ' + m.text) if m.type == 'error' else None)
        baslangic = datetime.datetime(2026, 12, 7, 8, 0, 0, tzinfo=datetime.timezone(datetime.timedelta(hours=3)))
        sayfa.clock.install(time=baslangic)
        sayfa.goto(f'http://127.0.0.1:{PORT}/index.html')
        sayfa.clock.pause_at(baslangic + datetime.timedelta(seconds=1))
        g = lambda ad: sayfa.screenshot(path=os.path.join(CIKTI, ad + '.png'))

        def bekle(ms):  # sahte saati ve gerçek zamanı birlikte ilerlet (geçiş efektleri için)
            sayfa.clock.run_for(ms)
            sayfa.wait_for_timeout(ms)

        print('1) Boş başlangıç')
        g('01-bos')
        kontrol('Egzersizlerim boş mesajı', sayfa.locator('.bos-kutu').count() == 1)
        kontrol('Tüm Egzersizler kutusunda Ekle var', sayfa.locator('#tumEgzersizler [data-id="nefes-uzatma"] .btn-ekle').inner_text().strip() == 'Ekle')
        kontrol('Tarih yazısı', sayfa.locator('#tarih').inner_text() == '7 Aralık, Pazartesi', sayfa.locator('#tarih').inner_text())
        kontrol('Tema köprüye bildirildi', ['tema', 'gunduz'] in sayfa.evaluate('window.__kopru'))

        print('2) Kutuya dokununca yapılış penceresi')
        sayfa.locator('#tumEgzersizler [data-id="nefes-uzatma"] h3').click()
        sayfa.clock.run_for(500)
        bekle(450)
        g('02-pencere-eklenmemis')
        metin = sayfa.locator('#pencere').inner_text()
        kontrol('Yapılış: 4 saniye nefes al', '4 saniye nefes al.' in metin)
        kontrol('Yapılış: 10 saniye tut', '10 saniye tut.' in metin)
        kontrol('Yapılış: 5 saniye ver', '5 saniye ver.' in metin)
        kontrol('Yapılış: Günde 10 kez', 'Günde 10 kez' in metin)
        kontrol('Başla kilitli', sayfa.locator('#pencere [data-eylem="basla-kilitli"]').count() == 1)

        sayfa.locator('#pencere [data-eylem="basla-kilitli"]').click(force=True)
        bekle(250)
        g('03-baslamak-icin-ekle')
        kontrol('Kilitli Başla uyarı verir', 'önce egzersizi ekle' in sayfa.locator('#tost').inner_text())

        print('3) Pencereden ekle')
        sayfa.locator('#pEkle').click()
        bekle(300)
        g('04-pencere-eklendi')
        kontrol('Pencerede Ekli yazıyor', sayfa.locator('#pencere .btn.ekli').inner_text().strip() == 'Ekli')
        kontrol('Pencerede Başla açık', sayfa.locator('#pencere [data-eylem="calis"]').count() == 1)
        kontrol('Bildirim izni istendi', ['bildirimIzniIste'] in sayfa.evaluate('window.__kopru'))
        h = son_hatirlatici(sayfa)
        kontrol('Hatırlatıcı köprüye gitti (09:00, açık)', h and h[0]['saat'] == '09:00' and h[0]['acik'] is True and h[0]['hedef'] == 10, h)
        sayfa.locator('#pencere [data-eylem="kapat-pencere"]').click()
        bekle(400)
        g('05-ana-eklendi')
        kontrol('Egzersizlerim kartı', sayfa.locator('#egzersizlerim .benim').count() == 1)
        kontrol('Tüm Egzersizler kutusunda Ekli', sayfa.locator('#tumEgzersizler [data-id="nefes-uzatma"] .btn-ekli').inner_text().strip() == 'Ekli')
        kontrol('Alev 0', sayfa.locator('#egzersizlerim .alev b').inner_text() == '0')

        print('4) Egzersiz ekranı ve sayaç')
        sayfa.locator('#egzersizlerim .btn-basla').click()
        sayfa.clock.run_for(400)
        bekle(400)
        g('06-calisma-bos')
        kontrol('Daire Başla diyor', sayfa.locator('#dUst').inner_text() == 'Başla')
        kontrol('Ekran açık tutuluyor', ['ekranAcik', True] in sayfa.evaluate('window.__kopru'))
        sayfa.locator('#daire').click()
        sayfa.clock.run_for(1200)
        g('07a-nefes-al')
        kontrol('1. adım Nefes al', sayfa.locator('#dUst').inner_text() == 'Nefes al')
        kontrol('Sayaç 3 (4 sn adımın 1,2. saniyesi)', sayfa.locator('#dSayi').inner_text() == '3', sayfa.locator('#dSayi').inner_text())
        sayfa.clock.run_for(3000)  # 4,2 sn
        g('07b-tut')
        kontrol('2. adım Tut (otomatik geçti)', sayfa.locator('#dUst').inner_text() == 'Tut')
        kontrol('Tut sayacı 10', sayfa.locator('#dSayi').inner_text() == '10', sayfa.locator('#dSayi').inner_text())
        sayfa.clock.run_for(10000)  # 14,2 sn
        g('07c-ver')
        kontrol('3. adım Ver', sayfa.locator('#dUst').inner_text() == 'Ver')
        kontrol('Ver sayacı 5', sayfa.locator('#dSayi').inner_text() == '5', sayfa.locator('#dSayi').inner_text())
        kontrol('Sesli/titreşimli uyarı', sayfa.evaluate("window.__kopru.filter(x => x[0] === 'titret').length") == 3)
        sayfa.clock.run_for(5000)  # 19,2 sn
        g('08-tur-bitti')
        kontrol('Tur tamam', 'Tur tamam' in sayfa.locator('#daire').inner_text())
        kontrol('Bugün 1/10', sayfa.locator('#cBugun').inner_text() == 'Bugün 1/10 tur', sayfa.locator('#cBugun').inner_text())
        h = son_hatirlatici(sayfa)
        kontrol('Hatırlatıcıya bugünkü tur gitti', h[0]['tur'] == 1 and h[0]['tarih'] == '2026-12-07', h)
        sayfa.clock.run_for(2000)
        kontrol('Daire yeniden Başla', sayfa.locator('#dUst').inner_text() == 'Başla')

        print('5) Durdurma sayılmaz')
        sayfa.locator('#cDugme').click()
        sayfa.clock.run_for(3000)
        sayfa.locator('#cDugme').click()
        sayfa.clock.run_for(300)
        kontrol('Durdurulan tur sayılmadı', sayfa.locator('#cBugun').inner_text() == 'Bugün 1/10 tur')
        kontrol('Durduruldu mesajı', 'sayılmadı' in sayfa.locator('#cMesaj').inner_text())

        print('6) Tutma süresini artır: verme yarısı olur')
        sayfa.locator('[data-eylem="ayar-artir"]').click()
        sayfa.locator('[data-eylem="ayar-artir"]').click()
        sayfa.clock.run_for(100)
        adimlar = sayfa.locator('#cAdimlar').inner_text().replace('\n', ' ')
        kontrol('Tut 12 sn, Ver 6 sn', '12 sn' in adimlar and '6 sn' in adimlar, adimlar)
        sayfa.locator('[data-eylem="ayar-artir"]').click()
        sayfa.clock.run_for(100)
        adimlar = sayfa.locator('#cAdimlar').inner_text().replace('\n', ' ')
        kontrol('Tut 13 sn, Ver 6,5 sn', '13 sn' in adimlar and '6,5 sn' in adimlar, adimlar)
        sayfa.locator('[data-eylem="ayar-azalt"]').click()
        sayfa.clock.run_for(100)
        g('09-tut-12')

        print('7) Kalan 9 tur → günlük hedef ve alev')
        for i in range(9):
            sayfa.locator('#cDugme').click()
            sayfa.clock.run_for(4000 + 12000 + 6000 + 300)
            sayfa.clock.run_for(1900)
        sayfa.clock.run_for(50)
        kontrol('Bugün 10/10', sayfa.locator('#cBugun').inner_text() == 'Bugün 10/10 tur', sayfa.locator('#cBugun').inner_text())
        kontrol('Alev yandı (1)', sayfa.locator('#cAlev .alev.yanik b').inner_text() == '1')
        kontrol('Rekor tutma 12', sayfa.evaluate("NEFES.kayit('nefes-uzatma').rekor") == 12)
        kontrol('Kutlama mesajı kalıyor', 'Alevin yandı: 1 günlük seri' in sayfa.locator('#cMesaj').inner_text(), sayfa.locator('#cMesaj').inner_text())
        g('10-hedef-tamam')
        sayfa.locator('#cDugme').click()
        sayfa.clock.run_for(23000)
        kontrol('Fazladan tur sayılır (11)', 'Bugün 11/10' in sayfa.locator('#cBugun').inner_text())

        print('8) Egzersiz içinden bildirim saati')
        sayfa.clock.run_for(2000)
        sayfa.locator('#cZil').click()
        bekle(300)
        g('11-bildirim-diyalogu')
        sayfa.fill('#bSaat', '07:30')
        h = son_hatirlatici(sayfa)
        kontrol('Saat 07:30 köprüye gitti', h[0]['saat'] == '07:30', h)
        kontrol('Bugünkü hedef bitti bilgisi köprüde', h[0]['tur'] == 11 and h[0]['seri'] == 1 and h[0]['seriSonGun'] == '2026-12-07', h)
        sayfa.locator('#bAcik').click()
        h = son_hatirlatici(sayfa)
        kontrol('Bildirim kapatılınca köprüde kapalı', h[0]['acik'] is False, h)
        sayfa.locator('#bAcik').click()
        kontrol('Yeniden açıldı', son_hatirlatici(sayfa)[0]['acik'] is True)
        kontrol('Ekrandaki zil 07:30', '07:30' in sayfa.locator('#cZil').inner_text())
        sayfa.locator('#diyalog [data-eylem="kapat-diyalog"]').click()
        bekle(300)

        print('9) Geri tuşu sırası')
        kontrol('Geri: egzersiz ekranı kapanır', sayfa.evaluate('window.nefesGeri()') is True)
        bekle(400)
        g('12-ana-tamam')
        kontrol('Kartta 11/10 ve yanık alev', sayfa.locator('#egzersizlerim .alev.yanik').count() == 1)
        kontrol('Ana sayfada geri: uygulama arka plana', sayfa.evaluate('window.nefesGeri()') is False)
        kontrol('Ekran kararabilir (kapatınca)', ['ekranAcik', False] in sayfa.evaluate('window.__kopru'))

        print('10) Ayarlar ve Gece görünümü')
        sayfa.locator('[data-sekme="ayarlar"]').click()
        bekle(300)
        g('13-ayarlar-gunduz')
        kontrol('Ayarlar: sürüm', 'Nefes 1.0.1' in sayfa.locator('#sayfa-ayarlar').inner_text())
        kontrol('Ayarlar: tam vaktinde satırı', sayfa.locator('[data-eylem="kesin-alarm"]').count() == 1)
        sayfa.locator('[data-tema="gece"]').click()
        bekle(400)
        g('14-ayarlar-gece')
        kontrol('Gece köprüye bildirildi', ['tema', 'gece'] in sayfa.evaluate('window.__kopru'))
        sayfa.locator('[data-sekme="egzersizler"]').click()
        bekle(300)
        g('15-ana-gece')
        sayfa.locator('#egzersizlerim .benim h3').click()
        bekle(450)
        g('16-pencere-gece')
        sayfa.locator('#pencere [data-eylem="calis"]').click()
        bekle(400)
        sayfa.locator('#cDugme').click()
        sayfa.clock.run_for(6000)
        g('17-calisma-gece-tut')
        sayfa.evaluate('window.nefesArkaPlan()')
        sayfa.clock.run_for(100)
        kontrol('Arka plana geçince tur yarıda kalır', 'yarıda kaldı' in sayfa.locator('#cMesaj').inner_text())
        sayfa.evaluate('window.nefesGeri()')
        bekle(400)

        print('11) Ertesi gün ve seri')
        sayfa.clock.run_for(24 * 3600 * 1000 - 120000)  # 8 Aralık sabahı
        bekle(100)
        kontrol('Yeni gün: tarih 8 Aralık', sayfa.locator('#tarih').inner_text().startswith('8 Aralık'), sayfa.locator('#tarih').inner_text())
        kontrol('Yeni gün: alev sönük ama seri 1', sayfa.locator('#egzersizlerim .alev:not(.yanik) b').inner_text() == '1')
        kontrol('Yeni gün: 0/10', '0' in sayfa.locator('#egzersizlerim .tur-sayi').inner_text())
        h = son_hatirlatici(sayfa)
        kontrol('Köprü: yeni gün, tur 0, seri 1 (dün)', h[0]['tarih'] == '2026-12-08' and h[0]['tur'] == 0 and h[0]['seri'] == 1 and h[0]['seriSonGun'] == '2026-12-07', h)
        g('18-ertesi-gun')

        print('12) Seri hesabı (kayıtlı geçmişle)')
        sonuc = sayfa.evaluate("""(() => {
          const k = { gunler: {}, hedef: 10, hedefler: {} };
          const g = d => k.gunler[d] = 10;
          g('2026-12-01'); g('2026-12-02'); g('2026-12-03'); k.gunler['2026-12-04'] = 9; g('2026-12-05'); g('2026-12-06');
          const k2 = JSON.parse(JSON.stringify(k)); k2.hedefler['2026-12-04'] = 9;
          return [NEFES.seriHesapla(k, '2026-12-07'), NEFES.seriHesapla(k, '2026-12-06'), NEFES.seriHesapla(k, '2026-12-08'),
                  NEFES.istatistik(k), NEFES.gunKaydir('2026-03-01', -1), NEFES.gunKaydir('2024-12-31', 1), NEFES.seriHesapla(k2, '2026-12-07')];
        })()""")
        kontrol('Bugün eksik, dünle 2 gün seri', sonuc[0] == 2, sonuc)
        kontrol('Bugün tamam: 2 gün', sonuc[1] == 2, sonuc)
        kontrol('Bir gün atlanınca seri 0', sonuc[2] == 0, sonuc)
        kontrol('En uzun 3, toplam 5 gün, 59 tur', sonuc[3] == {'toplam': 5, 'enUzun': 3, 'toplamTur': 59}, sonuc)
        kontrol('O günün kendi hedefiyle (9) seri 6 olur', sonuc[6] == 6, sonuc)
        kontrol('Gün kaydırma (ay ve yıl geçişi)', sonuc[4] == '2026-02-28' and sonuc[5] == '2025-01-01', sonuc)

        print('13) Kayıt kalıcı mı (sayfayı yeniden aç)')
        sayfa.reload()
        bekle(300)
        kontrol('Yeniden açılınca Gece ve ekli egzersiz duruyor', sayfa.evaluate("document.body.dataset.tema") == 'gece' and sayfa.locator('#egzersizlerim .benim').count() == 1)
        kontrol('Bildirim saati duruyor', 'Her gün 07:30' in sayfa.locator('#egzersizlerim .kart-bilgi').inner_text())

        print('14) Çıkarma: geçmiş silinmez')
        sayfa.locator('#tumEgzersizler [data-id="nefes-uzatma"] .btn-ekli').click()
        bekle(300)
        g('19-cikar-onay')
        sayfa.locator('#diyalog [data-eylem="onayla"]').click()
        bekle(300)
        kontrol('Çıkarıldı', sayfa.locator('#egzersizlerim .benim').count() == 0)
        kontrol('Köprü listesi boş', son_hatirlatici(sayfa) == [])
        sayfa.locator('#tumEgzersizler [data-id="nefes-uzatma"] .btn-ekle').click()
        bekle(300)
        kontrol('Yeniden eklenince seri geri geldi', sayfa.locator('#egzersizlerim .alev b').inner_text() == '1')

        print('15) Bildirime dokununca egzersiz ekranı açılır')
        bekle(5200)
        sayfa.evaluate("window.nefesAc('nefes-uzatma')")
        bekle(400)
        kontrol('Bildirimden egzersiz ekranı', sayfa.evaluate('NEFES.C.acik') is True and sayfa.locator('#calisma').is_visible())
        g('20-bildirimden-acildi')

        print('16) Turu geri al')
        kontrol('Bugün tur yokken Turu geri al gizli', sayfa.locator('#cGeriAl').is_hidden())
        sayfa.locator('[data-eylem="ayar-artir"]').click()
        sayfa.locator('[data-eylem="ayar-artir"]').click()
        bekle(100)
        for i in range(2):
            sayfa.locator('#cDugme').click()
            sayfa.clock.run_for(4000 + 14000 + 7000 + 300)
            sayfa.clock.run_for(1900)
        kontrol('İki tur: 2/10, rekor 14', 'Bugün 2/10' in sayfa.locator('#cBugun').inner_text() and sayfa.evaluate("NEFES.kayit('nefes-uzatma').rekor") == 14,
                sayfa.locator('#cBugun').inner_text())
        kontrol('Turu geri al görünür', sayfa.locator('#cGeriAl').is_visible())
        bekle(300)
        g('21-geri-al-dugmesi')
        sayfa.locator('#cGeriAl').click()
        bekle(300)
        g('22-geri-alindi')
        kontrol('Geri alınca 1/10', 'Bugün 1/10' in sayfa.locator('#cBugun').inner_text(), sayfa.locator('#cBugun').inner_text())
        kontrol('Rekor 14 kalır (ilk 14 sn tur duruyor)', sayfa.evaluate("NEFES.kayit('nefes-uzatma').rekor") == 14)
        kontrol('Geri alındı mesajı ve Vazgeç', 'geri alındı' in sayfa.locator('#cMesaj').inner_text() and 'Vazgeç' in sayfa.locator('#tost').inner_text())
        kontrol('Köprüye 1 tur gitti', son_hatirlatici(sayfa)[0]['tur'] == 1)
        sayfa.locator('#cGeriAl').click()
        bekle(300)
        kontrol('İkinci geri alma: 0/10, rekor 12ye döndü', 'Bugün 0/10' in sayfa.locator('#cBugun').inner_text() and sayfa.evaluate("NEFES.kayit('nefes-uzatma').rekor") == 12,
                [sayfa.locator('#cBugun').inner_text(), sayfa.evaluate("NEFES.kayit('nefes-uzatma').rekor")])
        kontrol('Tur kalmayınca Turu geri al gizlenir', sayfa.locator('#cGeriAl').is_hidden())
        sayfa.locator('#tost button').click()
        bekle(300)
        kontrol('Vazgeç: tur ve rekor geri geldi', 'Bugün 1/10' in sayfa.locator('#cBugun').inner_text() and sayfa.evaluate("NEFES.kayit('nefes-uzatma').rekor") == 14)
        sayfa.evaluate("(() => { const k = NEFES.kayit('nefes-uzatma'); k.gunler[NEFES.gunAnahtari()] = 10; window.nefesOnPlan(); })()")
        bekle(100)
        kontrol('10/10: alev yanık, seri 2', sayfa.locator('#cAlev .alev.yanik b').inner_text() == '2')
        sayfa.locator('#cGeriAl').click()
        bekle(300)
        kontrol('10. tur geri alınınca alev söner, seri 1', sayfa.locator('#cAlev .alev:not(.yanik) b').inner_text() == '1' and 'Bugün 9/10' in sayfa.locator('#cBugun').inner_text())
        kontrol('Ana sayfadaki kart da 9/10', '9' in sayfa.locator('#egzersizlerim .tur-sayi').inner_text())
        sayfa.locator('#cDugme').click()
        sayfa.clock.run_for(1000)
        kontrol('Tur sürerken Turu geri al kapalı', sayfa.locator('#cGeriAl').is_disabled())
        sayfa.locator('#cDugme').click()
        sayfa.clock.run_for(300)
        kontrol('Durdurulan tur sayılmadı (9/10)', 'Bugün 9/10' in sayfa.locator('#cBugun').inner_text())

        print('17) Sesle başlat (“Başla”)')
        son_dinle = lambda: sayfa.evaluate("(() => { const l = window.__kopru.filter(x => x[0] === 'dinle'); return l.length ? l[l.length - 1] : null; })()")
        bekle(300)
        kontrol('Sesle başlat düğmesi görünür ve kapalı', sayfa.locator('#cSesli').is_visible() and 'Sesle başlat' in sayfa.locator('#cSesli').inner_text())
        kontrol('Kapalıyken dinleme istenmiyor', son_dinle() == ['dinle', False], son_dinle())
        g('23-sesle-baslat-kapali')
        sayfa.evaluate("window.__mikVer = false")
        sayfa.locator('#cSesli').click()
        bekle(200)
        kontrol('İzin verilmezse kapalı kalır ve söyler', 'Sesle başlat' in sayfa.locator('#cSesli').inner_text() and 'Mikrofon izni verilmedi' in sayfa.locator('#tost').inner_text()
                and sayfa.evaluate('NEFES.durum.sesliKomut') is False, sayfa.locator('#cSesli').inner_text())
        sayfa.evaluate("window.__mikVer = true")
        sayfa.locator('#cSesli').click()
        bekle(200)
        kontrol('Dokununca izin yeniden istendi', sayfa.evaluate("window.__kopru.filter(x => x[0] === 'mikrofonIzniIste').length") == 2)
        kontrol('İzin gelince dinliyor', son_dinle() == ['dinle', True] and 'Dinliyor' in sayfa.locator('#cSesli').inner_text(), sayfa.locator('#cSesli').inner_text())
        g('25-dinliyor')
        sayfa.evaluate("window.nefesDinleme('izin-yok')")
        kontrol('İzin sonradan kalkarsa: Mikrofon izni gerekli', 'Mikrofon izni gerekli' in sayfa.locator('#cSesli').inner_text())
        g('24-mikrofon-izni-gerekli')
        sayfa.locator('#cSesli').click()
        bekle(200)
        kontrol('Dokununca izin sorulur, sonra dinler', sayfa.evaluate("window.__kopru.filter(x => x[0] === 'mikrofonIzniIste').length") == 3 and 'Dinliyor' in sayfa.locator('#cSesli').inner_text())
        sayfa.evaluate('window.nefesSesliBasla()')
        sayfa.clock.run_for(1200)
        kontrol('“Başla” duyulunca tur başladı', sayfa.evaluate('NEFES.C.durum') == 'calisiyor' and sayfa.locator('#dUst').inner_text() == 'Nefes al')
        kontrol('Tur sürerken dinleme durdu', son_dinle() == ['dinle', False], son_dinle())
        kontrol('Düğme: Tur bitince yeniden dinler', 'Tur bitince' in sayfa.locator('#cSesli').inner_text())
        g('26-sesle-basladi')
        sayfa.clock.run_for(4000 + 14000 + 7000)
        bekle(100)
        kontrol('Tur bitince yeniden dinliyor', son_dinle() == ['dinle', True] and 'Dinliyor' in sayfa.locator('#cSesli').inner_text())
        kontrol('Sesle başlayan tur sayıldı (10/10)', 'Bugün 10/10' in sayfa.locator('#cBugun').inner_text(), sayfa.locator('#cBugun').inner_text())
        sayfa.evaluate('window.nefesSesliBasla()')
        sayfa.clock.run_for(900)
        kontrol('“Tur tamam” görünürken de “Başla” turu başlatır', sayfa.evaluate('NEFES.C.durum') == 'calisiyor')
        sayfa.locator('#cDugme').click()
        sayfa.clock.run_for(300)
        kontrol('Durdurulunca dinleme yeniden açılır', sayfa.evaluate('NEFES.C.durum') == 'bos' and son_dinle() == ['dinle', True])
        sayfa.locator('#cZil').click()
        bekle(300)
        sayfa.evaluate('window.nefesSesliBasla()')
        bekle(100)
        kontrol('Pencere açıkken “Başla” yok sayılır', sayfa.evaluate('NEFES.C.durum') != 'calisiyor')
        kontrol('Yok sayınca yeniden dinler', son_dinle() == ['dinle', True])
        sayfa.locator('#diyalog [data-eylem="kapat-diyalog"]').click()
        bekle(300)
        sayfa.evaluate('window.nefesArkaPlan()')
        kontrol('Arka planda dinleme durur', son_dinle() == ['dinle', False])
        sayfa.evaluate('window.nefesOnPlan()')
        bekle(100)
        kontrol('Öne gelince yeniden dinler', son_dinle() == ['dinle', True])
        sayfa.evaluate('window.nefesGeri()')
        bekle(400)
        kontrol('Egzersiz ekranı kapanınca dinleme durur', son_dinle() == ['dinle', False])
        sayfa.locator('[data-sekme="ayarlar"]').click()
        bekle(300)
        kontrol('Ayarlar: Sesle başlat açık görünüyor', sayfa.locator('[data-ayar="sesliKomut"]').is_checked())
        g('27-ayarlar-sesle-baslat')
        sayfa.locator('[data-ayar="sesliKomut"]').click()
        bekle(100)
        kontrol('Ayarlar: kapatıldı', sayfa.evaluate('NEFES.durum.sesliKomut') is False)
        sayfa.locator('[data-sekme="egzersizler"]').click()
        bekle(300)
        sayfa.locator('#egzersizlerim .btn-basla').click()
        bekle(400)
        kontrol('Kapalıyken egzersiz ekranında dinlenmez', son_dinle() == ['dinle', False] and 'Sesle başlat' in sayfa.locator('#cSesli').inner_text())
        kontrol('Ayar kalıcı (kapalı kaydedildi)', sayfa.evaluate("JSON.parse(localStorage.getItem('nefes.durum.v1')).sesliKomut") is False)

        print('18) Yeni egzersizler')
        yazi = lambda s: sayfa.locator(s).inner_text()
        sayfa.evaluate('window.nefesGeri()')
        bekle(400)
        adlar = sayfa.locator('#tumEgzersizler .satir h3').all_inner_texts()
        kontrol('Tüm Egzersizler: 5 egzersiz', adlar == ['Nefes Uzatma ve Ses Gürlüğü Egzersizi', 'Diyafram Nefesi', 'Patlak Lastik', '4-7-8', '5-5-5'], adlar)
        kontrol('Nefes Uzatma kaydı yeni alanlarla', sayfa.evaluate("NEFES.kayit('nefes-uzatma').hedef") == 10)
        g('28-tum-egzersizler')
        sayfa.locator('#tumEgzersizler [data-id="4-7-8"] h3').click()
        bekle(450)
        metin = yazi('#pencere')
        kontrol('4-7-8 yapılışı ve uyarı', all(x in metin for x in ['4 saniye nefes al.', '7 saniye nefes tut.', '8 saniye nefes ver.', 'Günde 4 kez', 'Andrew Weil']), metin)
        g('29-pencere-478')
        sayfa.locator('#pEkle').click()
        bekle(300)
        h = son_hatirlatici(sayfa)
        kontrol('Yeni egzersizin bildirimi ötekiyle aynı saatte (07:30)', [x['saat'] for x in h if x['id'] == '4-7-8'] == ['07:30'], h)
        sayfa.locator('#pencere [data-eylem="calis"]').click()
        bekle(400)
        sayfa.locator('#cDugme').click()
        sayfa.clock.run_for(1000)
        kontrol('4-7-8: Nefes al, 3', yazi('#dUst') == 'Nefes al' and yazi('#dSayi') == '3', [yazi('#dUst'), yazi('#dSayi')])
        sayfa.clock.run_for(3500)
        kontrol('4-7-8: Nefes tut, 7', yazi('#dUst') == 'Nefes tut' and yazi('#dSayi') == '7', [yazi('#dUst'), yazi('#dSayi')])
        sayfa.clock.run_for(7000)
        kontrol('4-7-8: Nefes ver, 8', yazi('#dUst') == 'Nefes ver' and yazi('#dSayi') == '8', [yazi('#dUst'), yazi('#dSayi')])
        g('30-478-ver')
        sayfa.clock.run_for(8000)
        kontrol('4-7-8: tur sayıldı, 1/4', 'Bugün 1/4' in yazi('#cBugun'), yazi('#cBugun'))
        sayfa.clock.run_for(2000)
        sayfa.locator('[data-eylem="hedef-azalt"]').click()
        bekle(100)
        kontrol('Hedef 3 olunca 1/3', 'Bugün 1/3' in yazi('#cBugun'), yazi('#cBugun'))
        kontrol('Köprüye yeni hedef gitti', [x['hedef'] for x in son_hatirlatici(sayfa) if x['id'] == '4-7-8'] == [3])
        sayfa.locator('[data-eylem="hedef-artir"]').click()
        bekle(100)
        kontrol('Hedef yeniden 4', 'Bugün 1/4' in yazi('#cBugun'))
        g('31-hedef-ayari')
        sayfa.evaluate('window.nefesGeri()')
        bekle(400)

        sayfa.locator('#tumEgzersizler [data-id="patlak-lastik"] .btn-ekle').click()
        bekle(300)
        sayfa.locator('#egzersizlerim [data-id="patlak-lastik"] .btn-basla').click()
        bekle(400)
        kontrol('Patlak Lastik adımları serbest', yazi('#cAdimlar').count('serbest') == 2, yazi('#cAdimlar'))
        sayfa.locator('#cDugme').click()
        sayfa.clock.run_for(2500)
        kontrol('Serbest adım ileri sayar (2)', yazi('#dUst') == 'Nefes al' and yazi('#dSayi') == '2', [yazi('#dUst'), yazi('#dSayi')])
        kontrol('Serbest adımda Sonraki adım ve Durdur', 'Sonraki adım' in yazi('#cDugme') and sayfa.locator('#cDurdur').is_visible())
        g('32-patlak-nefes-al')
        sayfa.locator('#daire').click()
        sayfa.clock.run_for(12300)
        kontrol('Tıslayarak ver, 12', yazi('#dUst') == 'Tıslayarak ver' and yazi('#dSayi') == '12', [yazi('#dUst'), yazi('#dSayi')])
        kontrol('Son adımda Bitti', 'Bitti' in yazi('#cDugme'))
        g('33-patlak-tisla')
        sayfa.locator('#cDugme').click()
        bekle(100)
        kontrol('Tur sayıldı, 1/10', 'Bugün 1/10' in yazi('#cBugun'), yazi('#cBugun'))
        kontrol('Tıslama mesajı', 'Bu tur 12,3 sn tısladın.' in yazi('#cMesaj'), yazi('#cMesaj'))
        kontrol('Rekor 12,3', sayfa.evaluate("NEFES.kayit('patlak-lastik').rekor") == 12.3)
        kontrol('Adımlarda ölçülen süreler', '2,5 sn' in yazi('#cAdimlar') and '12,3 sn' in yazi('#cAdimlar'), yazi('#cAdimlar'))
        g('34-patlak-bitti')
        sayfa.clock.run_for(2000)
        sayfa.locator('#daire').click(); sayfa.clock.run_for(3000)
        sayfa.locator('#daire').click(); sayfa.clock.run_for(15000)
        sayfa.locator('#daire').click()
        bekle(100)
        kontrol('Yeni rekor 15', 'Yeni rekor!' in yazi('#cMesaj') and sayfa.evaluate("NEFES.kayit('patlak-lastik').rekor") == 15, yazi('#cMesaj'))
        g('35-yeni-rekor')
        sayfa.locator('#cGeriAl').click()
        bekle(200)
        kontrol('Geri alınca rekor 12,3', sayfa.evaluate("NEFES.kayit('patlak-lastik').rekor") == 12.3)
        sayfa.locator('#cDugme').click()
        sayfa.clock.run_for(1500)
        sayfa.locator('#cDurdur').click()
        bekle(100)
        kontrol('Serbest turda Durdur: sayılmadı', 'Bugün 1/10' in yazi('#cBugun') and 'sayılmadı' in yazi('#cMesaj'))
        sayfa.locator('#cDugme').click()
        sayfa.clock.run_for(100)
        sayfa.locator('#daire').click()
        kontrol('400 ms içindeki dokunuş adımı geçirmez', yazi('#dUst') == 'Nefes al')
        sayfa.clock.run_for(600)
        sayfa.locator('#cDurdur').click()
        bekle(100)
        sayfa.evaluate('window.nefesGeri()')
        bekle(400)

        for eid in ['5-5-5', 'diyafram']:
            sayfa.locator(f'#tumEgzersizler [data-id="{eid}"] .btn-ekle').click()
            bekle(300)
        sayfa.locator('#egzersizlerim [data-id="5-5-5"] .btn-basla').click()
        bekle(400)
        sayfa.locator('#cDugme').click()
        sayfa.clock.run_for(1000)
        kontrol('5-5-5: Çek', yazi('#dUst') == 'Çek' and yazi('#dSayi') == '4')
        sayfa.clock.run_for(5000)
        kontrol('5-5-5: Tut', yazi('#dUst') == 'Tut')
        sayfa.clock.run_for(5000)
        kontrol('5-5-5: Geri ver', yazi('#dUst') == 'Geri ver')
        sayfa.clock.run_for(5200)
        kontrol('5-5-5: tur sayıldı', 'Bugün 1/10' in yazi('#cBugun'), yazi('#cBugun'))
        sayfa.evaluate('window.nefesGeri()')
        bekle(400)
        sayfa.locator('#egzersizlerim [data-id="diyafram"] .btn-basla').click()
        bekle(400)
        sayfa.locator('#daire').click(); sayfa.clock.run_for(4000)
        sayfa.locator('#daire').click(); sayfa.clock.run_for(6000)
        sayfa.locator('#daire').click()
        bekle(100)
        kontrol('Diyafram: verme süresi mesajı', 'Bu tur nefesi 6 sn boyunca verdin.' in yazi('#cMesaj'), yazi('#cMesaj'))
        g('36-diyafram-bitti')
        sayfa.evaluate('window.nefesGeri()')
        bekle(400)
        g('37-ana-bes-egzersiz')
        kontrol('Egzersizlerim: 5 kart', sayfa.locator('#egzersizlerim .benim').count() == 5)
        h = son_hatirlatici(sayfa)
        kontrol('Hepsinin bildirimi aynı saatte', len(h) == 5 and len(set(x['saat'] for x in h)) == 1, h)
        sayfa.locator('#egzersizlerim [data-id="5-5-5"] .btn-basla').click()
        bekle(400)
        sayfa.evaluate("window.nefesAc('*')")
        bekle(400)
        kontrol('Toplu bildirime dokununca ana sayfa', sayfa.evaluate('NEFES.C.acik') is False)
        sayfa.locator('#egzersizlerim [data-id="patlak-lastik"] h3').click()
        bekle(450)
        kontrol('Patlak Lastik penceresi: rekor ve kendi hızında', 'en uzun tıslama' in yazi('#pencere') and 'Kendi hızında' in yazi('#pencere'), yazi('#pencere'))
        g('38-pencere-patlak')
        sayfa.locator('#pencere [data-eylem="kapat-pencere"]').click()
        bekle(400)

        print('19) Eski sürümün kaydı')
        b2 = tarayici.new_context(viewport={'width': 390, 'height': 844}, device_scale_factor=2, is_mobile=True, has_touch=True,
                                  locale='tr-TR', timezone_id='Europe/Istanbul')
        eski = {'surum': 1, 'tema': 'gunduz', 'ses': True, 'titresim': True, 'eklenen': ['nefes-uzatma'],
                'egz': {'nefes-uzatma': {'ayar': {'tut': 12}, 'bildirim': {'acik': True, 'saat': '07:30'},
                                         'gunler': {'2026-12-05': 10, '2026-12-06': 10, '2026-12-07': 3}, 'rekor': 12,
                                         'sonTurlar': [{'gun': '2026-12-07', 'tut': 12, 'oncekiRekor': 10}]}}}
        b2.add_init_script(SAHTE_KOPRU + "\nif (!localStorage.getItem('nefes.durum.v1')) localStorage.setItem('nefes.durum.v1', " + json.dumps(json.dumps(eski)) + ");")
        s2 = b2.new_page()
        s2.on('pageerror', lambda e: hatalar.append('pageerror (eski): ' + str(e)))
        s2.clock.install(time=datetime.datetime(2026, 12, 7, 10, 0, 0, tzinfo=datetime.timezone(datetime.timedelta(hours=3))))
        s2.goto(f'http://127.0.0.1:{PORT}/index.html')
        s2.clock.pause_at(datetime.datetime(2026, 12, 7, 10, 0, 1, tzinfo=datetime.timezone(datetime.timedelta(hours=3))))
        s2.clock.run_for(300)
        kontrol('Eski kayıt: seri 2, bugün 3/10', s2.locator('#egzersizlerim .alev b').inner_text() == '2' and '3' in s2.locator('#egzersizlerim .tur-sayi').inner_text())
        kontrol('Eski kayıt: geçmiş günlere hedef 10 yazıldı', s2.evaluate("NEFES.kayit('nefes-uzatma').hedefler['2026-12-05']") == 10)
        s2.locator('#egzersizlerim .btn-basla').click()
        s2.clock.run_for(400)
        s2.locator('#cGeriAl').click()
        s2.clock.run_for(200)
        kontrol('Eski tur kaydı geri alınınca rekor 10', s2.evaluate("NEFES.kayit('nefes-uzatma').rekor") == 10 and 'Bugün 2/10' in s2.locator('#cBugun').inner_text())
        b2.close()

        tarayici.close()
    srv.shutdown()
    print()
    if hatalar:
        print('Sayfa hataları:')
        for h in hatalar:
            print('  ' + h)
    basarisiz = [a for a, k in kontroller if not k]
    print(f'{len(kontroller) - len(basarisiz)}/{len(kontroller)} kontrol geçti.')
    print('Ekran görüntüleri: ' + CIKTI)
    sys.exit(1 if basarisiz or hatalar else 0)


if __name__ == '__main__':
    main()
