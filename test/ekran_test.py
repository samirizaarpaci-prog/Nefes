"""Nefes uygulama sayfasının uçtan uca denemesi.

Kullanım: python3 test/ekran_test.py [ekran_goruntusu_klasoru]
Sayfayı telefon boyutunda açar, sahte bir telefon köprüsü (NefesAndroid) takar,
saati elle ilerleterek turları çalıştırır ve her adımda ekran görüntüsü alır.
"""
import datetime
import functools
import hashlib
import http.server
import json
import os
import socketserver
import sys
import threading
import time
import uuid
from urllib.parse import parse_qs, urlparse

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
  kopyala(t) { window.__kopru.push(['kopyala', t]); return true; },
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

API_ANAHTARI = 'AIzaSyBBkKrSm7xFkXMC9lMcPPxJEpLQKNDO-0o'
NO_ABC = '0123456789ABCDEFGHJKMNPQRSTVWXYZ'


def uye_no(uid):
    """Bilgi Odası'nın test/uyeno_test.py'sindeki formülün aynısı: aynı kişinin bütün uygulamalarda aynı numarası olur."""
    b = hashlib.sha256(('bilgi-odasi-uye:' + uid).encode()).digest()
    n = int.from_bytes(b[:5], 'big')
    t = ''
    for _ in range(8):
        t = NO_ABC[n % 32] + t
        n //= 32
    return t[:4] + '-' + t[4:]


class SahteFirebase:
    """Denemeler için sahte Firebase; Bilgi Odası'nın test/fake_firebase.py'sinden (eşzamanlı Playwright için) uyarlandı.
    Identity Toolkit, securetoken ve Firestore'un Nefes'in kullandığı kadarı.
    users/{uid}: üye yalnızca kendi kaydını kendi e-postasıyla yazar (ad en çok 40 harf, en çok 5 eski ad, since ve last 10 harf,
    updatedAt sunucu saatiyle), kendi kaydını okur ve siler; firestore.rules'taki users/ bölümünün denetimi.
    stats/{uid} ve interest/{uid}: üye yalnızca kendi belgesini siler. Başka her Firestore isteği reddedilir ve sayılır."""
    CORS = {'Access-Control-Allow-Origin': '*', 'Access-Control-Allow-Headers': '*', 'Access-Control-Allow-Methods': 'GET,POST,PATCH,DELETE,OPTIONS'}
    RED = {'error': {'code': 403, 'status': 'PERMISSION_DENIED', 'message': 'Missing or insufficient permissions.'}}

    def __init__(self):
        self.users = {}      # e-posta -> {uid, password, name, verified, created}
        self.tokens = {}     # idToken -> e-posta
        self.refresh = {}    # refreshToken -> e-posta
        self.members = {}    # uid -> Firestore alanları (yöneticinin üye listesi)
        self.oob = []
        self.silinen = []
        self.uye_yazma = 0
        self.red = 0
        self.diger = []      # Nefes'in dokunmaması gereken Firestore istekleri
        self.istek_sayisi = 0
        self.created_ms = 1795683600000  # 2026-11-26 09:00 UTC (lookup'ta createdAt)

    def kullanici_ekle(self, email, password, name, verified=False):
        self.users[email] = {'uid': 'u' + uuid.uuid4().hex[:10], 'password': password, 'name': name, 'verified': verified, 'created': self.created_ms}
        return self.users[email]['uid']

    def issue(self, email):
        tid, rt = 'id-' + uuid.uuid4().hex, 'rt-' + uuid.uuid4().hex
        self.tokens[tid] = email
        self.refresh[rt] = email
        return tid, rt

    def auth_json(self, email):
        u = self.users[email]
        tid, rt = self.issue(email)
        return {'localId': u['uid'], 'email': email, 'displayName': u['name'], 'idToken': tid, 'refreshToken': rt, 'expiresIn': '3600'}

    def reply(self, route, status, body):
        route.fulfill(status=status, body=json.dumps(body), headers=dict(self.CORS, **{'Content-Type': 'application/json'}))

    def err(self, route, msg, status=400):
        self.reply(route, status, {'error': {'code': status, 'message': msg}})

    def isle(self, route):
        rq = route.request
        if rq.method == 'OPTIONS':
            route.fulfill(status=204, headers=self.CORS, body='')
            return
        self.istek_sayisi += 1
        u = urlparse(rq.url)
        if parse_qs(u.query).get('key', [''])[0] != API_ANAHTARI:
            return self.err(route, 'API_KEY_INVALID')
        if u.netloc == 'securetoken.googleapis.com':
            rt = parse_qs(rq.post_data or '').get('refresh_token', [''])[0]
            email = self.refresh.get(rt)
            if not email or email not in self.users:
                return self.err(route, 'INVALID_REFRESH_TOKEN')
            tid, nrt = self.issue(email)
            return self.reply(route, 200, {'id_token': tid, 'refresh_token': nrt, 'expires_in': '3600', 'user_id': self.users[email]['uid']})
        if u.netloc == 'firestore.googleapis.com':
            if not u.path.startswith('/v1/projects/bilgi-odasi/databases/(default)/documents'):
                self.diger.append((rq.method, u.path))
                return self.reply(route, 403, self.RED)
            email = self.tokens.get((rq.headers.get('authorization') or '').replace('Bearer ', ''))
            uid = self.users[email]['uid'] if email in self.users else None
            yol = u.path.split('/documents')[-1]
            if yol == ':commit':
                w = json.loads(rq.post_data)['writes']
                ad = w[0].get('update', {}).get('name', '') if len(w) == 1 else ''
                if '/documents/users/' not in ad:
                    self.diger.append(('commit', ad))
                    return self.reply(route, 403, self.RED)
                doc_uid = ad.split('/documents/users/')[-1]
                f = w[0]['update'].get('fields') or {}
                tr = w[0].get('updateTransforms') or []
                names = ((f.get('names') or {}).get('arrayValue') or {}).get('values')
                sv = lambda k: (f.get(k) or {}).get('stringValue')
                iyi = (uid and doc_uid == uid and set(f) <= {'name', 'email', 'names', 'since', 'last'}
                       and sv('name') is not None and len(sv('name')) <= 40 and sv('email') == (email or '').lower()
                       and 'names' in f and len(names or []) <= 5 and len(sv('since') or '') == 10 and len(sv('last') or '') == 10
                       and any(t.get('fieldPath') == 'updatedAt' and t.get('setToServerValue') == 'REQUEST_TIME' for t in tr))
                if not iyi:
                    self.red += 1
                    return self.reply(route, 403, self.RED)
                self.members[doc_uid] = dict(f, updatedAt={'timestampValue': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())})
                self.uye_yazma += 1
                return self.reply(route, 200, {'writeResults': [{}], 'commitTime': 'now'})
            parca = yol.strip('/').split('/')
            if len(parca) == 2 and parca[0] == 'users' and rq.method == 'GET':
                if not uid or parca[1] != uid:
                    return self.reply(route, 403, self.RED)
                if parca[1] not in self.members:
                    return self.reply(route, 404, {'error': {'code': 404, 'status': 'NOT_FOUND', 'message': 'not found'}})
                return self.reply(route, 200, {'name': 'projects/bilgi-odasi/databases/(default)/documents/users/' + parca[1], 'fields': self.members[parca[1]]})
            if len(parca) == 2 and parca[0] in ('users', 'stats', 'interest') and rq.method == 'DELETE':
                if not uid or parca[1] != uid:
                    return self.reply(route, 403, self.RED)
                self.silinen.append(parca[0] + '/' + parca[1])
                if parca[0] == 'users':
                    self.members.pop(parca[1], None)
                return self.reply(route, 200, {})
            self.diger.append((rq.method, yol))
            return self.reply(route, 403, self.RED)
        op = u.path.split('accounts:')[-1]
        b = json.loads(rq.post_data or '{}')
        if op == 'signUp':
            e = b['email'].lower()
            if e in self.users:
                return self.err(route, 'EMAIL_EXISTS')
            if len(b['password']) < 6:
                return self.err(route, 'WEAK_PASSWORD : Password should be at least 6 characters')
            self.kullanici_ekle(e, b['password'], '')
            return self.reply(route, 200, self.auth_json(e))
        if op == 'signInWithPassword':
            e = b['email'].lower()
            if e not in self.users or self.users[e]['password'] != b['password']:
                return self.err(route, 'INVALID_LOGIN_CREDENTIALS')
            return self.reply(route, 200, self.auth_json(e))
        tok_email = self.tokens.get(b.get('idToken', ''))
        if op == 'update':
            if not tok_email or tok_email not in self.users:
                return self.err(route, 'INVALID_ID_TOKEN')
            if 'displayName' in b:
                self.users[tok_email]['name'] = b.get('displayName', '')
            if b.get('password'):
                self.users[tok_email]['password'] = b['password']
            return self.reply(route, 200, self.auth_json(tok_email))
        if op == 'sendOobCode':
            loc = rq.headers.get('x-firebase-locale')
            if b['requestType'] == 'VERIFY_EMAIL':
                if not tok_email:
                    return self.err(route, 'INVALID_ID_TOKEN')
                self.oob.append(('VERIFY_EMAIL', tok_email, loc))
                return self.reply(route, 200, {'email': tok_email})
            self.oob.append(('PASSWORD_RESET', b['email'].lower(), loc))
            return self.reply(route, 200, {'email': b['email']})
        if op == 'lookup':
            if not tok_email or tok_email not in self.users:
                return self.err(route, 'USER_NOT_FOUND')
            x = self.users[tok_email]
            return self.reply(route, 200, {'users': [{'localId': x['uid'], 'email': tok_email, 'emailVerified': x['verified'], 'displayName': x['name'], 'createdAt': str(x['created'])}]})
        if op == 'delete':
            if not tok_email or tok_email not in self.users:
                return self.err(route, 'INVALID_ID_TOKEN')
            del self.users[tok_email]
            return self.reply(route, 200, {})
        self.err(route, 'UNKNOWN_OP')


def alanlar(d):
    """Firestore alan biçimine çevir (denemelerde hazır üye kaydı için)."""
    out = {}
    for k, v in d.items():
        if isinstance(v, list):
            out[k] = {'arrayValue': {'values': [{'stringValue': x} for x in v]}} if v else {'arrayValue': {}}
        else:
            out[k] = {'stringValue': v}
    return out


def oku(f):
    """Firestore alanlarından düz sözlük."""
    out = {}
    for k, v in f.items():
        if 'stringValue' in v:
            out[k] = v['stringValue']
        elif 'arrayValue' in v:
            out[k] = [x.get('stringValue') for x in v['arrayValue'].get('values', [])]
        else:
            out[k] = v
    return out


hatalar = []
kontroller = []


def konsol(m, etiket=''):
    """Sayfanın konsol hataları denemeyi düşürür; sahte Firebase'in beklenen hata cevapları (yanlış şifre, henüz olmayan
    üye kaydı gibi) tarayıcının "Failed to load resource" satırı olarak düşer, onlar sayılmaz."""
    if m.type != 'error':
        return
    url = m.location.get('url', '') if isinstance(m.location, dict) else ''
    if 'Failed to load resource' in m.text and 'googleapis.com' in url:
        return
    hatalar.append('console' + etiket + ': ' + m.text)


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
        fb = SahteFirebase()
        baglam.route('**/*.googleapis.com/**', fb.isle)
        sayfa = baglam.new_page()
        sayfa.on('pageerror', lambda e: hatalar.append('pageerror: ' + str(e)))
        sayfa.on('console', konsol)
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
        kontrol('Yeni kurulumda Yenilikler penceresi çıkmaz', sayfa.locator('#diyalogPerde').is_hidden())
        kontrol('Hesapsız açılış: sunucuya hiç istek gitmez', fb.istek_sayisi == 0 and sayfa.evaluate('NEFES.oturum()') is None)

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
        kontrol('Ayarlar: en üstte Hesap bölümü (hesapsız)', sayfa.locator('#sayfa-ayarlar .bolum').first.locator('h2').inner_text() == 'Hesap'
                and 'Üye ol ya da giriş yap' in sayfa.locator('#sayfa-ayarlar [data-eylem="hesap-ac"]').inner_text())
        bag = sayfa.evaluate("[...document.querySelectorAll('#sayfa-ayarlar a.ayar-sira')].map(a => a.getAttribute('href'))")
        kontrol('Ayarlar: Gizlilik Politikası ve Hesap silme bağlantıları', bag == ['https://samirizaarpaci-prog.github.io/nefes/gizlilik.html', 'https://samirizaarpaci-prog.github.io/nefes/hesap-silme.html'], bag)
        sayfa.locator('[data-eylem="yenilikler"]').click()
        bekle(300)
        g('13b-yenilikler')
        ytxt = sayfa.locator('#diyalog').inner_text()
        kontrol('Ayarlar → Yenilikler: bütün sürümler', 'Yenilikler' in ytxt and 'Sürüm 1.0.7' in ytxt and 'Sürüm 1.0.6' in ytxt and 'Sürüm 1.0.1' in ytxt and '4 Köşe' in ytxt, ytxt[:200])
        sayfa.locator('#diyalogPerde').click(position={'x': 8, 'y': 8})
        bekle(300)
        kontrol('Yenilikler dışına dokununca kapanır', sayfa.locator('#diyalogPerde').is_hidden())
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
        kontrol('Tüm Egzersizler: 5 egzersiz', adlar == ['Nefes Uzatma ve Ses Gürlüğü Egzersizi', 'Diyafram Nefesi', 'Patlak Lastik', '4-7-8', '4 Köşe'], adlar)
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
        kontrol('4 Köşe kartı (eski kimliği 5-5-5)', sayfa.locator('#egzersizlerim .benim[data-id="5-5-5"] h3').inner_text() == '4 Köşe'
                and '5 sn al · 5 sn tut · 5 sn ver · 5 sn bekle' in sayfa.locator('#tumEgzersizler').inner_text())
        sayfa.locator('#egzersizlerim .benim[data-id="5-5-5"] h3').click()
        bekle(450)
        yp = sayfa.evaluate("[...document.querySelectorAll('#pencere .yapilis li')].map(li => [li.className, li.querySelector('.no').textContent, li.querySelector('p').textContent])")
        kontrol('4 Köşe yapılışı: 4 adım', yp == [['al', '1', '5 saniye diyafram nefesi al.'], ['tut', '2', '5 saniye nefesi tut.'],
                                                ['ver', '3', '5 saniye nefesi ver.'], ['bekle', '4', '5 saniye nefes almadan bekle.']], yp)
        kontrol('4. adımın rengi ayrı', sayfa.evaluate("getComputedStyle(document.querySelector('#pencere .yapilis .bekle .no')).backgroundColor")
                not in [sayfa.evaluate("getComputedStyle(document.querySelector('#pencere .yapilis .%s .no')).backgroundColor" % t) for t in ('al', 'tut', 'ver')])
        g('35b-dort-kose-yapilis')
        sayfa.evaluate('window.nefesGeri()')
        bekle(450)
        sayfa.locator('#egzersizlerim [data-id="5-5-5"] .btn-basla').click()
        bekle(400)
        seritler = sayfa.evaluate("[...document.querySelectorAll('#cAdimlar li')].map(li => [li.dataset.tur, li.querySelector('.ad').textContent, li.querySelector('b').textContent])")
        kontrol('4 Köşe: 4 adım şeridi, her biri 5 sn', seritler == [['al', '1. Nefes al', '5 sn'], ['tut', '2. Tut', '5 sn'], ['ver', '3. Ver', '5 sn'], ['bekle', '4. Bekle', '5 sn']], seritler)
        tasma = sayfa.evaluate("[...document.querySelectorAll('#cAdimlar li .ad')].some(e => e.scrollWidth > e.clientWidth + 1)")
        kontrol('Adım adları kutulara sığıyor', not tasma)
        sayfa.locator('#cDugme').click()
        sayfa.clock.run_for(1000)
        kontrol('4 Köşe: Nefes al', yazi('#dUst') == 'Nefes al' and yazi('#dSayi') == '4')
        sayfa.clock.run_for(5000)
        kontrol('4 Köşe: Tut', yazi('#dUst') == 'Tut')
        sayfa.clock.run_for(5000)
        kontrol('4 Köşe: Ver', yazi('#dUst') == 'Ver')
        sayfa.clock.run_for(5000)
        olc = sayfa.evaluate("parseFloat(document.querySelector('.top').style.transform.replace('scale(', ''))")
        kontrol('4 Köşe: Bekle (nefes almadan), daire boş kalır', yazi('#dUst') == 'Bekle' and sayfa.evaluate("document.querySelector('#daire').dataset.adim") == 'bekle'
                and yazi('#dAlt') == 'Adım 4/4' and abs(olc - 0.56) < 0.01, [yazi('#dUst'), olc])
        g('35c-dort-kose-bekle')
        sayfa.clock.run_for(2000)
        kontrol('4 Köşe: beklerken tur sayılmaz', 'Bugün 0/10' in yazi('#cBugun'), yazi('#cBugun'))
        sayfa.clock.run_for(3200)
        kontrol('4 Köşe: 4 adım bitince tur sayıldı (20 sn)', 'Bugün 1/10' in yazi('#cBugun'), yazi('#cBugun'))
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

        print('20) Merdiven sekmesi')
        ic_yukseklik = lambda: sayfa.evaluate("document.querySelector('#sayfa-merdiven .hafta-ic').offsetHeight")
        sekmeler = [x.strip() for x in sayfa.locator('#sekmeler .sekme').all_inner_texts()]
        kontrol('Sekmeler: Egzersizler, Merdiven, Ayarlar', sekmeler == ['Egzersizler', 'Merdiven', 'Ayarlar'], sekmeler)
        sayfa.locator('[data-sekme="merdiven"]').click()
        bekle(300)
        kontrol('1. Hafta kutusu', '1. Hafta' in yazi('#sayfa-merdiven .hafta-bas'))
        kontrol('Başta kapalı', ic_yukseklik() == 0, ic_yukseklik())
        g('39-merdiven-kapali')
        sayfa.locator('#sayfa-merdiven .hafta-bas').click()
        bekle(500)
        kontrol('Dokununca aşağı açılır', ic_yukseklik() > 150, ic_yukseklik())
        adlar = sayfa.locator('#sayfa-merdiven .m-yazi b').all_inner_texts()
        nolar = sayfa.locator('#sayfa-merdiven .m-no').all_inner_texts()
        kontrol('Numaralı sıra: Diyafram Nefesi, Patlak Lastik, 4-7-8, 4 Köşe', adlar == ['Diyafram Nefesi', 'Patlak Lastik', '4-7-8', '4 Köşe'] and nolar == ['1', '2', '3', '4'], [adlar, nolar])
        kontrol('Bugünkü durum görünür', '1/10' in yazi('#sayfa-merdiven [data-id="5-5-5"]'), yazi('#sayfa-merdiven [data-id="5-5-5"]'))
        g('40-merdiven-acik')
        sayfa.locator('#sayfa-merdiven [data-id="patlak-lastik"]').click()
        bekle(450)
        kontrol('Egzersize dokununca penceresi açılır', yazi('#pencere h2') == 'Patlak Lastik')
        sayfa.locator('#pencere [data-eylem="calis"]').click()
        bekle(400)
        sayfa.locator('#cDugme').click(); sayfa.clock.run_for(2000)
        sayfa.locator('#daire').click(); sayfa.clock.run_for(9000)
        sayfa.locator('#daire').click()
        bekle(100)
        sayfa.evaluate('window.nefesGeri()')
        bekle(400)
        kontrol('Tur sonrası Merdiven güncellenir (2/10)', '2/10' in yazi('#sayfa-merdiven [data-id="patlak-lastik"]') and not sayfa.locator('#sayfa-merdiven').is_hidden(),
                yazi('#sayfa-merdiven [data-id="patlak-lastik"]'))
        sayfa.reload()
        bekle(300)
        sayfa.locator('[data-sekme="merdiven"]').click()
        bekle(400)
        kontrol('Açık kalması hatırlanır', ic_yukseklik() > 150, ic_yukseklik())
        sayfa.locator('#sayfa-merdiven .hafta-bas').click()
        bekle(500)
        kontrol('Yeniden dokununca kapanır', ic_yukseklik() == 0, ic_yukseklik())
        kontrol('Geri tuşu: Merdiven → Egzersizler', sayfa.evaluate('window.nefesGeri()') is True and not sayfa.locator('#sayfa-egzersizler').is_hidden())

        print('21) Üyelik (isteğe bağlı): Hesabım')
        yazi = lambda s: sayfa.locator(s).inner_text()

        def bekle_ki(kosul, sure=8000):  # sunucu cevabını bekle (sahte saat ve gerçek zaman birlikte)
            for _ in range(sure // 100):
                if (kosul() if callable(kosul) else sayfa.evaluate(kosul)):
                    return True
                bekle(100)
            return False

        def gonder():
            sayfa.locator('#hGonder').click()
            bekle_ki("!document.querySelector('#hGonder') || !document.querySelector('#hGonder').disabled")
            bekle(200)

        def son_uye_kaydi(uid):
            return oku(fb.members[uid]) if uid in fb.members else None

        eklenen_once = sayfa.evaluate('NEFES.durum.eklenen.slice()')
        bugun = sayfa.evaluate('NEFES.gunAnahtari()')
        sayfa.locator('[data-sekme="ayarlar"]').click()
        bekle(300)
        g('50-ayarlar-hesapsiz')
        sayfa.locator('#sayfa-ayarlar [data-eylem="hesap-ac"]').click()
        bekle(400)
        kontrol('Hesabım açılır: Giriş yap', sayfa.locator('#hesapEkrani').is_visible() and yazi('#hBaslik') == 'Giriş yap')
        kontrol('Bilgi Odası/Hareket hesabıyla girilebilir notu', 'Bilgi Odası ya da Hareket hesabın varsa' in yazi('#hGovde'))
        kontrol('Üyelik isteğe bağlı notu', 'Üyelik isteğe bağlı' in yazi('#hGovde'))
        g('51-giris-yap')
        kontrol('Geri tuşu Hesabım\'ı kapatır', sayfa.evaluate('window.nefesGeri()') is True)
        bekle(400)
        kontrol('Hesabım kapandı, Ayarlar açık', sayfa.locator('#hesapEkrani').is_hidden() and not sayfa.locator('#sayfa-ayarlar').is_hidden())
        sayfa.locator('#sayfa-ayarlar [data-eylem="hesap-ac"]').click()
        bekle(400)

        print('21a) Üye ol: doğum tarihi, veli izni, şifre')
        sayfa.locator('[data-eylem="h-sekme"][data-v="uye"]').click()
        bekle(200)
        kontrol('Üye ol: önce doğum tarihi sorulur', 'Önce doğum tarihini seç.' in yazi('#hGovde') and yazi('#hBaslik') == 'Üye ol')
        kontrol('Doğum tarihi telefonda kalır notu', 'hiçbir yere gönderilmez' in yazi('#hGovde'))
        sayfa.locator('[data-eylem="h-yas-devam"]').click()
        bekle(100)
        kontrol('Doğum tarihi seçilmeden geçilmez', 'Doğum ayını ve yılını seç.' in yazi('#hGovde'))
        sayfa.select_option('#hAy', '5')
        sayfa.select_option('#hYil', '2012')
        g('52-dogum-tarihi')
        sayfa.locator('[data-eylem="h-yas-devam"]').click()
        bekle(200)
        kontrol('18 yaşından küçük: Velim izin verdi anahtarı', sayfa.locator('#hVeli').count() == 1)
        sayfa.fill('#hAd', 'Sami')
        sayfa.fill('#hEposta', 'sami@ornek.com')
        sayfa.fill('#hSifre', 'kisa123')
        sayfa.locator('#hGonder').click()
        bekle(100)
        kontrol('Veli izni olmadan üye olunmaz', 'velinin izni' in yazi('#hGovde'))
        sayfa.locator('.veli-satir').click()
        bekle(100)
        kontrol('Veli izni açıldı', sayfa.locator('#hVeli').is_checked())
        sayfa.locator('#hGonder').click()
        bekle(100)
        kontrol('Şifre en az 8 karakter', 'Şifre en az 8 karakter olmalı.' in yazi('#hGovde'))
        kontrol('Hata sonrası yazılanlar kaybolmaz', sayfa.input_value('#hAd') == 'Sami' and sayfa.input_value('#hEposta') == 'sami@ornek.com')
        sayfa.locator('#hSifre').fill('nefes1234')
        sayfa.locator('.sifre-goz').click()
        kontrol('Şifreyi göster', sayfa.get_attribute('#hSifre', 'type') == 'text')
        g('53-uye-ol')
        gonder()
        kontrol('Üye olundu', bekle_ki("!!(NEFES.oturum() && NEFES.oturum().no)"))
        bekle(300)
        uid = fb.users['sami@ornek.com']['uid']
        kontrol('Hesap Firebase\'de, adıyla', fb.users['sami@ornek.com']['name'] == 'Sami' and fb.users['sami@ornek.com']['password'] == 'nefes1234')
        kontrol('Türkçe doğrulama e-postası gönderildi', ('VERIFY_EMAIL', 'sami@ornek.com', 'tr') in fb.oob, fb.oob)
        kontrol('Bildirim: Hesabın oluşturuldu', 'Hesabın oluşturuldu' in yazi('#tost'))
        bekle_ki(lambda: fb.uye_yazma >= 1)
        uk = son_uye_kaydi(uid)
        kontrol('Üye kaydı yazıldı (users/uid): ad, e-posta, eski adlar, katıldığı ve son açtığı gün',
                uk and uk['name'] == 'Sami' and uk['email'] == 'sami@ornek.com' and uk['names'] == [] and uk['since'] == bugun and uk['last'] == bugun
                and set(fb.members[uid]) == {'name', 'email', 'names', 'since', 'last', 'updatedAt'}, uk)
        kontrol('Hesabım: ad, e-posta, Doğrulanmadı', 'Sami' in yazi('#hKim') and 'sami@ornek.com' in yazi('#hKim') and yazi('#hDogrulama') == 'Doğrulanmadı')
        kontrol('E-postanı doğrula notu', sayfa.locator('#hDogrula').count() == 1)
        no = uye_no(uid)
        kontrol('Üye No Bilgi Odası\'nın formülüyle aynı', yazi('#hUyeNo') == 'Üye No: ' + no and sayfa.evaluate('NEFES.oturum().no') == no, [yazi('#hUyeNo'), no])
        st = sayfa.evaluate("""() => { const e = document.querySelector('#hUyeNo'); return { fs: parseFloat(getComputedStyle(e).fontSize), son: document.querySelector('#hGovde').lastElementChild === e }; }""")
        kontrol('Üye No küçük yazıyla, en altta', st['fs'] <= 13 and st['son'], st)
        kontrol('Üye No sayfadaki hesaplamayla da aynı', sayfa.evaluate('NEFES.uyeNo(%s)' % json.dumps(uid)) == no)
        g('54-hesabim-dogrulanmadi')
        sayfa.locator('#hUyeNo').click()
        bekle(200)
        kontrol('Üye No\'ya dokununca kopyalanır', ['kopyala', no] in sayfa.evaluate('window.__kopru') and 'Üye No kopyalandı' in yazi('#tost'))
        sayfa.locator('[data-eylem="h-dogruladim"]').click()
        bekle_ki("!document.querySelector('[data-eylem=\"h-dogruladim\"]').disabled")
        kontrol('Doğrulamadan "Doğruladım": henüz değil', 'Henüz doğrulanmamış' in yazi('#hGovde'))
        sayfa.locator('[data-eylem="h-yeniden"]').click()
        bekle_ki("!document.querySelector('[data-eylem=\"h-yeniden\"]').disabled")
        kontrol('Doğrulama e-postası yeniden', len([x for x in fb.oob if x[0] == 'VERIFY_EMAIL']) == 2 and 'yeniden gönderdik' in yazi('#hGovde'))
        fb.users['sami@ornek.com']['verified'] = True
        sayfa.locator('[data-eylem="h-dogruladim"]').click()
        bekle_ki("!document.querySelector('#hDogrula')")
        bekle(100)
        kontrol('Doğrulandı', 'E-postan doğrulandı.' in yazi('#hGovde') and 'Doğrulandı' in yazi('#hDogrulama'))
        g('55-hesabim-dogrulandi')

        print('21b) Adımı değiştir, şifremi değiştir')
        sayfa.locator('[data-eylem="h-ad"]').click()
        bekle(300)
        sayfa.fill('#dAd', '  ')
        sayfa.locator('[data-eylem="h-ad-kaydet"]').click()
        bekle(100)
        kontrol('Ad boş olamaz', 'Adını yaz.' in yazi('#diyalog'))
        sayfa.fill('#dAd', 'Sami Rıza')
        g('56-ad-degistir')
        yazma_once = fb.uye_yazma
        sayfa.locator('[data-eylem="h-ad-kaydet"]').click()
        bekle_ki("document.querySelector('#diyalogPerde').hidden")
        kontrol('Ad değişti (Firebase\'de de)', fb.users['sami@ornek.com']['name'] == 'Sami Rıza' and 'Sami Rıza' in yazi('#hKim') and 'Üye numaran aynı kaldı' in yazi('#tost'))
        bekle_ki(lambda: fb.uye_yazma > yazma_once)
        uk = son_uye_kaydi(uid)
        kontrol('Üye kaydında yeni ad, eskisi eski adlarda', uk['name'] == 'Sami Rıza' and uk['names'] == ['Sami'], uk)
        kontrol('Ad değişince Üye No aynı', yazi('#hUyeNo') == 'Üye No: ' + no)
        sayfa.locator('[data-eylem="h-sifre"]').click()
        bekle(300)
        sayfa.fill('#dEski', 'yanlis1234')
        sayfa.fill('#dYeni', 'kisa')
        sayfa.locator('[data-eylem="h-sifre-kaydet"]').click()
        bekle(100)
        kontrol('Yeni şifre en az 8 karakter', 'Yeni şifre en az 8 karakter olmalı.' in yazi('#diyalog'))
        sayfa.fill('#dYeni', 'yenisifre1')
        sayfa.fill('#dYeni2', 'yenisifre2')
        sayfa.locator('[data-eylem="h-sifre-kaydet"]').click()
        bekle(100)
        kontrol('Yeni şifreler aynı olmalı', 'Yeni şifreler aynı değil' in yazi('#diyalog'))
        sayfa.fill('#dYeni2', 'yenisifre1')
        sayfa.locator('[data-eylem="h-sifre-kaydet"]').click()
        bekle_ki("!document.querySelector('[data-eylem=\"h-sifre-kaydet\"]') || !document.querySelector('[data-eylem=\"h-sifre-kaydet\"]').disabled")
        kontrol('Eski şifre yanlışsa değişmez', 'Eski şifre yanlış.' in yazi('#diyalog') and fb.users['sami@ornek.com']['password'] == 'nefes1234')
        g('57-sifre-degistir')
        sayfa.fill('#dEski', 'nefes1234')
        sayfa.locator('[data-eylem="h-sifre-kaydet"]').click()
        bekle_ki("document.querySelector('#diyalogPerde').hidden")
        kontrol('Şifre değişti', fb.users['sami@ornek.com']['password'] == 'yenisifre1' and 'Şifren değişti' in yazi('#tost'))
        kontrol('Şifre değişince oturum sürer', sayfa.evaluate('NEFES.oturum() && NEFES.oturum().uid') == uid)

        print('21c) Çıkış, yanlış şifre, şifremi unuttum')
        sayfa.locator('[data-eylem="h-cikis"]').click()
        bekle(300)
        kontrol('Çıkış yapıldı; Hesabım giriş ekranına döndü', sayfa.evaluate('NEFES.oturum()') is None and yazi('#hBaslik') == 'Giriş yap' and 'Çıkış yapıldı' in yazi('#tost'))
        kontrol('Çıkışta egzersiz kayıtları yerinde', sayfa.evaluate('NEFES.durum.eklenen.slice()') == eklenen_once)
        kontrol('Oturum telefondan silindi', sayfa.evaluate("localStorage.getItem('nefes.oturum')") is None)
        sayfa.fill('#hEposta', 'sami@ornek.com')
        sayfa.fill('#hSifre', 'nefes1234')
        gonder()
        kontrol('Eski şifreyle girilmez', 'E-posta ya da şifre yanlış.' in yazi('#hGovde') and sayfa.evaluate('NEFES.oturum()') is None)
        sayfa.fill('#hEposta', '')
        sayfa.locator('[data-eylem="h-unuttum"]').click()
        bekle(100)
        kontrol('Şifremi unuttum: önce e-posta', 'Önce e-posta adresini yaz.' in yazi('#hGovde'))
        sayfa.fill('#hEposta', 'Sami@Ornek.com')
        sayfa.locator('[data-eylem="h-unuttum"]').click()
        bekle_ki("!document.querySelector('[data-eylem=\"h-unuttum\"]').disabled")
        kontrol('Türkçe şifre yenileme e-postası', ('PASSWORD_RESET', 'sami@ornek.com', 'tr') in fb.oob and 'şifre yenileme bağlantısını' in yazi('#hGovde'), fb.oob)
        g('58-sifremi-unuttum')

        print('21d) Bilgi Odası\'nda açılmış hesapla giriş')
        uid2 = fb.kullanici_ekle('ayse@ornek.com', 'bilgi1234', 'Ayşe Yılmaz', verified=True)
        fb.members[uid2] = alanlar({'name': 'Ayşe', 'email': 'ayse@ornek.com', 'names': ['Ayşecik'], 'since': '2026-11-26', 'last': '2026-12-01'})
        fb.members[uid2]['updatedAt'] = {'timestampValue': '2026-12-01T10:00:00Z'}
        yazma_once = fb.uye_yazma
        sayfa.fill('#hEposta', 'ayse@ornek.com')
        sayfa.fill('#hSifre', 'bilgi1234')
        gonder()
        kontrol('Bilgi Odası hesabıyla girildi', sayfa.evaluate('NEFES.oturum() && NEFES.oturum().uid') == uid2 and 'Giriş yapıldı' in yazi('#tost'))
        kontrol('Hesabım: Doğrulandı (Bilgi Odası\'nda doğrulanmış)', 'Doğrulandı' in yazi('#hDogrulama') and 'Ayşe Yılmaz' in yazi('#hKim'))
        bekle_ki(lambda: fb.uye_yazma > yazma_once)
        bekle_ki("!!NEFES.oturum().no")
        uk = son_uye_kaydi(uid2)
        kontrol('Mevcut üye kaydı: katıldığı gün korunur, eski ad eklenir, son açılış bugün',
                uk['name'] == 'Ayşe Yılmaz' and uk['names'] == ['Ayşe', 'Ayşecik'] and uk['since'] == '2026-11-26' and uk['last'] == bugun, uk)
        kontrol('Ayşe\'nin Üye No\'su da aynı formülle', yazi('#hUyeNo') == 'Üye No: ' + uye_no(uid2))
        kontrol('Girişte egzersiz kayıtları aynı kalır', sayfa.evaluate('NEFES.durum.eklenen.slice()') == eklenen_once)
        sayfa.evaluate('window.nefesOnPlan()')
        bekle(300)
        kontrol('Aynı gün yeniden açılınca üye kaydı tekrar yazılmaz', fb.uye_yazma == yazma_once + 1, fb.uye_yazma - yazma_once)
        sayfa.evaluate('window.nefesGeri()')
        bekle(400)
        kontrol('Ayarlar\'da hesap satırı: ad ve e-posta', 'Ayşe Yılmaz' in yazi('#sayfa-ayarlar [data-eylem="hesap-ac"]') and 'ayse@ornek.com' in yazi('#sayfa-ayarlar [data-eylem="hesap-ac"]'))
        g('59-ayarlar-hesapli')

        print('21e) Hesabımı sil')
        sayfa.locator('#sayfa-ayarlar [data-eylem="hesap-ac"]').click()
        bekle(400)
        sayfa.locator('[data-eylem="h-sil"]').click()
        bekle(300)
        dt = yazi('#diyalog')
        kontrol('Silme penceresi: ortak hesap uyarısı', 'Bilgi Odası' in dt and 'Hareket' in dt and 'sınıf' in dt and 'Egzersiz kayıtların bu telefonda kalır' in dt, dt[:200])
        sayfa.locator('#diyalogPerde').click(position={'x': 8, 'y': 8})
        bekle(300)
        kontrol('Dışına dokununca kapanmaz', sayfa.locator('#diyalogPerde').is_visible())
        sayfa.locator('[data-eylem="h-sil-onay"]').click()
        bekle(100)
        kontrol('Şifresiz silinmez', 'Onay için şifreni yaz.' in yazi('#diyalog'))
        sayfa.fill('#dSilSifre', 'yanlis1234')
        sayfa.locator('[data-eylem="h-sil-onay"]').click()
        bekle_ki("!document.querySelector('[data-eylem=\"h-sil-onay\"]') || !document.querySelector('[data-eylem=\"h-sil-onay\"]').disabled")
        kontrol('Yanlış şifreyle silinmez', 'Şifre yanlış.' in yazi('#diyalog') and 'ayse@ornek.com' in fb.users)
        g('60-hesap-sil')
        sayfa.fill('#dSilSifre', 'bilgi1234')
        sayfa.locator('[data-eylem="h-sil-onay"]').click()
        bekle_ki(lambda: 'ayse@ornek.com' not in fb.users)
        bekle(500)
        kontrol('Hesap silindi (giriş hesabı)', 'ayse@ornek.com' not in fb.users and sayfa.evaluate('NEFES.oturum()') is None)
        kontrol('Üye kaydı ve öteki kayıtlar da silindi', uid2 not in fb.members and {'users/' + uid2, 'stats/' + uid2, 'interest/' + uid2} <= set(fb.silinen), fb.silinen)
        kontrol('Silince Hesabım kapanır, bildirim', sayfa.locator('#hesapEkrani').is_hidden() and 'Hesabın silindi' in yazi('#tost'))
        kontrol('Silince egzersiz kayıtları yerinde', sayfa.evaluate('NEFES.durum.eklenen.slice()') == eklenen_once)
        kontrol('Ayarlar: hesapsız satır', 'Üye ol ya da giriş yap' in yazi('#sayfa-ayarlar [data-eylem="hesap-ac"]'))

        print('21f) Hesap başka yerde silinirse oturum kapanır')
        sayfa.locator('#sayfa-ayarlar [data-eylem="hesap-ac"]').click()
        bekle(400)
        sayfa.fill('#hEposta', 'sami@ornek.com')
        sayfa.fill('#hSifre', 'yenisifre1')
        gonder()
        kontrol('Yeniden giriş', sayfa.evaluate('NEFES.oturum() && NEFES.oturum().uid') == uid)
        bekle(300)
        del fb.users['sami@ornek.com']
        sayfa.reload()
        bekle(300)
        kontrol('Açılışta hesap yoksa oturum sessizce kapanır', bekle_ki("NEFES.oturum() === null") and sayfa.evaluate("localStorage.getItem('nefes.oturum')") is None)
        kontrol('Egzersiz kayıtları yine yerinde', sayfa.evaluate('NEFES.durum.eklenen.slice()') == eklenen_once)
        kontrol('Nefes Firestore\'da yalnızca users/ kaydını kullanır (başka koleksiyon yok)', fb.diger == [] and fb.red == 0, [fb.diger, fb.red])

        print('19) Eski sürümün kaydı')
        b2 = tarayici.new_context(viewport={'width': 390, 'height': 844}, device_scale_factor=2, is_mobile=True, has_touch=True,
                                  locale='tr-TR', timezone_id='Europe/Istanbul')
        eski = {'surum': 1, 'tema': 'gunduz', 'ses': True, 'titresim': True, 'eklenen': ['nefes-uzatma'],
                'egz': {'nefes-uzatma': {'ayar': {'tut': 12}, 'bildirim': {'acik': True, 'saat': '07:30'},
                                         'gunler': {'2026-12-05': 10, '2026-12-06': 10, '2026-12-07': 3}, 'rekor': 12,
                                         'sonTurlar': [{'gun': '2026-12-07', 'tut': 12, 'oncekiRekor': 10}]}}}
        b2.add_init_script(SAHTE_KOPRU + "\nif (!localStorage.getItem('nefes.durum.v1')) localStorage.setItem('nefes.durum.v1', " + json.dumps(json.dumps(eski)) + ");")
        b2.route('**/*.googleapis.com/**', fb.isle)
        s2 = b2.new_page()
        s2.on('pageerror', lambda e: hatalar.append('pageerror (eski): ' + str(e)))
        s2.on('console', lambda m: konsol(m, ' (eski)'))
        s2.clock.install(time=datetime.datetime(2026, 12, 7, 10, 0, 0, tzinfo=datetime.timezone(datetime.timedelta(hours=3))))
        s2.goto(f'http://127.0.0.1:{PORT}/index.html')
        s2.clock.pause_at(datetime.datetime(2026, 12, 7, 10, 0, 1, tzinfo=datetime.timezone(datetime.timedelta(hours=3))))
        s2.clock.run_for(300)
        s2.wait_for_timeout(300)
        yt = s2.locator('#diyalog').inner_text() if s2.locator('#diyalogPerde').is_visible() else ''
        s2.screenshot(path=os.path.join(CIKTI, '41a-guncellendi.png'))
        kontrol('1.0.5\'ten güncelleyince Yenilikler bir kez: 1.0.7 ve 1.0.6', 'Nefes güncellendi' in yt and 'Sürüm 1.0.7' in yt and 'Sürüm 1.0.6' in yt and 'Sürüm 1.0.5' not in yt, yt[:160])
        s2.locator('#diyalog [data-eylem="kapat-diyalog"]').click()
        s2.clock.run_for(300)
        kontrol('Görülen yenilik kaydedildi', s2.evaluate("localStorage.getItem('nefes.yenilik')") == '1.0.7')
        kontrol('Eski kayıt: seri 2, bugün 3/10', s2.locator('#egzersizlerim .alev b').inner_text() == '2' and '3' in s2.locator('#egzersizlerim .tur-sayi').inner_text())
        kontrol('Eski kayıt: geçmiş günlere hedef 10 yazıldı', s2.evaluate("NEFES.kayit('nefes-uzatma').hedefler['2026-12-05']") == 10)
        s2.locator('#egzersizlerim .btn-basla').click()
        s2.clock.run_for(400)
        s2.locator('#cGeriAl').click()
        s2.clock.run_for(200)
        kontrol('Eski tur kaydı geri alınınca rekor 10', s2.evaluate("NEFES.kayit('nefes-uzatma').rekor") == 10 and 'Bugün 2/10' in s2.locator('#cBugun').inner_text())
        s2.evaluate('window.nefesGeri()')
        s2.clock.run_for(400)
        s2.locator('[data-sekme="merdiven"]').click()
        s2.clock.run_for(100)
        s2.locator('#sayfa-merdiven .hafta-bas').click()
        s2.wait_for_timeout(500)
        s2.screenshot(path=os.path.join(CIKTI, '41-merdiven-gunduz.png'))
        kontrol('Gündüz görünümünde Merdiven açılır', s2.evaluate("document.querySelector('#sayfa-merdiven .hafta-ic').offsetHeight") > 150)
        b2.close()

        print('22) Telefonda eski adresten gelen kayıt (1.0.5 → 1.0.6)')
        b3 = tarayici.new_context(viewport={'width': 390, 'height': 844}, device_scale_factor=2, is_mobile=True, has_touch=True,
                                  locale='tr-TR', timezone_id='Europe/Istanbul')
        b3.route('**/*.googleapis.com/**', fb.isle)
        eski3 = {'surum': 1, 'tema': 'gece', 'ses': True, 'titresim': True, 'eklenen': ['4-7-8'],
                 'egz': {'4-7-8': {'bildirim': {'acik': True, 'saat': '21:00'}, 'gunler': {'2026-12-06': 4, '2026-12-07': 2}, 'rekor': 0, 'sonTurlar': []}}}
        b3.add_init_script(SAHTE_KOPRU + """
window.NefesAndroid.eskiVeri = function () { return sessionStorage.getItem('__eskiSilindi') ? '' : %s; };
window.NefesAndroid.eskiVeriSil = function () { window.__kopru.push(['eskiVeriSil']); sessionStorage.setItem('__eskiSilindi', '1'); };
""" % json.dumps(json.dumps(eski3)))
        s3 = b3.new_page()
        s3.on('pageerror', lambda e: hatalar.append('pageerror (telefon eski): ' + str(e)))
        s3.on('console', lambda m: konsol(m, ' (telefon eski)'))
        t3 = datetime.datetime(2026, 12, 7, 20, 0, 0, tzinfo=datetime.timezone(datetime.timedelta(hours=3)))
        s3.clock.install(time=t3)
        s3.goto(f'http://127.0.0.1:{PORT}/index.html')
        s3.clock.pause_at(t3 + datetime.timedelta(seconds=1))
        s3.clock.run_for(300)
        s3.wait_for_timeout(300)
        kontrol('Telefonun sakladığı eski kayıt yeni adrese yazıldı', s3.evaluate("JSON.parse(localStorage.getItem('nefes.durum.v1')).eklenen") == ['4-7-8'])
        kontrol('Telefondaki kopyası silindi', ['eskiVeriSil'] in s3.evaluate('window.__kopru'))
        kontrol('Gece görünümü eski kayıttan geldi', s3.evaluate('document.body.dataset.tema') == 'gece')
        kontrol('Güncelleme sonrası Yenilikler', 'Nefes güncellendi' in s3.locator('#diyalog').inner_text())
        s3.screenshot(path=os.path.join(CIKTI, '61-guncellendi-gece.png'))
        s3.locator('#diyalog [data-eylem="kapat-diyalog"]').click()
        s3.clock.run_for(300)
        kontrol('Eski kayıt: 4-7-8 Egzersizlerim\'de, seri 1, bugün 2/4', s3.locator('#egzersizlerim .benim[data-id="4-7-8"]').count() == 1
                and s3.locator('#egzersizlerim .alev b').inner_text() == '1' and '2/4' in s3.locator('#egzersizlerim .tur-sayi').inner_text())
        h3 = s3.evaluate("(() => { const l = window.__kopru.filter(x => x[0] === 'hatirlaticilar'); return l.length ? l[l.length - 1][1] : null; })()")
        kontrol('Eski kaydın bildirim saati telefona gitti (21:00)', h3 and h3[0]['saat'] == '21:00', h3)
        s3.reload()
        s3.clock.run_for(300)
        s3.wait_for_timeout(200)
        kontrol('Yeniden açılınca Yenilikler çıkmaz, kayıt yerinde', s3.locator('#diyalogPerde').is_hidden() and s3.locator('#egzersizlerim .benim[data-id="4-7-8"]').count() == 1)
        kontrol('Eski kayıt ikinci kez taşınmaz', ['eskiVeriSil'] not in s3.evaluate('window.__kopru'))
        # 1.0.6'dan 1.0.7'ye: yalnızca 1.0.7'nin yenilikleri; 5-5-5'in turları 4 Köşe'de
        s3.evaluate("""() => { localStorage.setItem('nefes.yenilik', '1.0.6');
            const d = NEFES.durum; d.eklenen.push('5-5-5');  // sayfa kapanırken kaydını yazarsa da aynısı olsun
            d.egz['5-5-5'] = { gunler: { '2026-12-06': 10, '2026-12-07': 3 }, bildirim: { acik: true, saat: '08:15' } };
            localStorage.setItem('nefes.durum.v1', JSON.stringify(d)); }""")
        s3.reload()
        s3.clock.run_for(300)
        s3.wait_for_timeout(200)
        yt3 = s3.locator('#diyalog').inner_text() if s3.locator('#diyalogPerde').is_visible() else ''
        kontrol('1.0.6\'dan güncelleyince yalnızca 1.0.7\'nin yenilikleri', 'Nefes güncellendi' in yt3 and 'Sürüm 1.0.7' in yt3 and '4 Köşe' in yt3 and 'Sürüm 1.0.6' not in yt3, yt3[:160])
        s3.screenshot(path=os.path.join(CIKTI, '62-yenilik-107.png'))
        s3.locator('#diyalog [data-eylem="kapat-diyalog"]').click()
        s3.clock.run_for(300)
        kart = s3.locator('#egzersizlerim .benim[data-id="5-5-5"]')
        kontrol('5-5-5\'in kaydı 4 Köşe adıyla yerinde (seri 1, bugün 3/10)', kart.locator('h3').inner_text() == '4 Köşe'
                and kart.locator('.alev b').inner_text() == '1' and '3/10' in kart.locator('.tur-sayi').inner_text(), kart.inner_text())
        h3b = s3.evaluate("(() => { const l = window.__kopru.filter(x => x[0] === 'hatirlaticilar'); return l.length ? l[l.length - 1][1] : null; })()")
        kontrol('Bildirimde yeni ad, saati aynı', any(x.get('id') == '5-5-5' and x.get('saat') == '08:15' and '4 Köşe' in json.dumps(x, ensure_ascii=False) for x in (h3b or [])), h3b)
        b3.close()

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
