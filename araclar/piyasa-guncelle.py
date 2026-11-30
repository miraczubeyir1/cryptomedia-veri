#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
CryptoMedia - piyasa verisi güncelleyici (CoinGecko -> statik dosyalar)

Ne yapar?
  CoinGecko'dan veriyi SİTE SUNUCUSU TARAFINDA, az sayıda istekle çeker ve 3 dosyaya yazar.
  Ziyaretçilerin tarayıcıları CoinGecko'ya hiç istek atmaz; sadece bu dosyaları okur.
  Saniyelik fiyat akışı ayrıca borsa WebSocket'inden gelir (assets/canli-fiyat.js).

  assets/piyasa-mini.js   -> toplam piyasa özeti + trend coinler        (küçük, ana sayfada kullanılır)
  assets/piyasa-liste.js  -> piyasa değerine göre ilk 250 coin           (yükselen/düşen, özet)
  assets/piyasa-detay.js  -> ilk 100 coinin ayrıntıları + mini grafik + bilgi bağlantıları

Kullanım:
  python araclar/piyasa-guncelle.py            (tek seferlik güncelleme)
  python araclar/piyasa-guncelle.py --dongu    (her 15 dk'da bir kendini yeniler; pencere açık kaldıkça çalışır)

Ücretsiz Demo anahtarı (isteğe bağlı, önerilir): ortam değişkeni CG_DEMO_KEY ya da
araclar/cg-anahtar.txt dosyasına anahtarı tek satır yazın. Anahtarsız da çalışır.

Kredi hesabı (Demo plan: ayda 10.000 çağrı): coin listesi 15 dk (2.880) + özet 30 dk (1.440) + trend ve trend ayrıntısı saatte bir
(1.440) + coin bilgi bağlantıları (~430) = ~6.200/ay. NFT güncelleyici günde bir 100 çağrı (~3.000/ay) kullanır; toplam ~9.200. Aralıkları kısaltmayın.
"""
import json, os, sys, time, urllib.request, urllib.error, urllib.parse

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VARLIK = os.path.join(KOK, 'assets')
BASE = 'https://api.coingecko.com/api/v3'
ARALIK = 15 * 60          # saniye (döngü modu)
TREND_ARALIK = 60 * 60    # trend listesi saatte bir
BILGI_YENILE = 7 * 24 * 3600  # coin bilgi bağlantıları haftada bir
BILGI_RUN = 8             # her çalışmada en fazla bu kadar coinin bilgisi çekilir
BILGI_N = 100             # bilgi bağlantıları (site, whitepaper...) tutulan coin sayısı
DETAY_N = 170             # mini grafik + ayrıntı (7g, ATH, arz) tutulan coin sayısı (altcoin sayfası ilk ~100'ü kullanır)
TREND_N = 15              # CoinGecko trend listesinden saklanacak coin sayısı (ücretsiz API en fazla 15 verir)
GLOBAL_ARALIK = 30 * 60   # toplam piyasa özeti 30 dakikada bir (kredi tasarrufu)
ARA = 3.0                 # istekler arası bekleme (sn)
SPARK_N = 42


def anahtar():
    k = os.environ.get('CG_DEMO_KEY', '').strip()
    if not k:
        try:
            with open(os.path.join(KOK, 'araclar', 'cg-anahtar.txt'), encoding='utf-8') as f:
                k = f.read().strip()
        except OSError:
            k = ''
    return k


def al(yol, deneme=3):
    url = BASE + yol
    basliklar = {'Accept': 'application/json', 'User-Agent': 'CryptoMedia-piyasa-guncelle/1.0'}
    k = anahtar()
    if k:
        basliklar['x-cg-demo-api-key'] = k
    for n in range(deneme):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=basliklar), timeout=30) as r:
                return json.loads(r.read().decode('utf-8'))
        except urllib.error.HTTPError as e:
            if e.code == 429 and n < deneme - 1:
                print('  429: 65 sn bekleniyor...')
                time.sleep(65)
                continue
            raise
        except (urllib.error.URLError, TimeoutError, OSError):
            if n < deneme - 1:
                time.sleep(5)
                continue
            raise


def yaz(ad, degisken, veri):
    """Dosyayı önce geçici adla yazıp yer değiştirir: yarım dosya hiç görünmez."""
    yol = os.path.join(VARLIK, ad)
    govde = 'window.%s=%s;\n' % (degisken, json.dumps(veri, ensure_ascii=False, separators=(',', ':')))
    gecici = yol + '.tmp'
    with open(gecici, 'w', encoding='utf-8') as f:
        f.write(govde)
    os.replace(gecici, yol)
    return len(govde)


def oku(ad, degisken):
    try:
        with open(os.path.join(VARLIK, ad), encoding='utf-8') as f:
            s = f.read().strip()
        on = 'window.%s=' % degisken
        if s.startswith(on):
            return json.loads(s[len(on):].rstrip(';'))
    except (OSError, ValueError):
        pass
    return None


def yuvarla(v, n=5):
    if not isinstance(v, (int, float)) or v != v:
        return None
    if v == 0:
        return 0
    return float('%.*g' % (n, v))


def seyrelt(dizi, n):
    if not dizi:
        return []
    if len(dizi) <= n:
        return [yuvarla(x, 5) for x in dizi]
    adim = (len(dizi) - 1) / (n - 1)
    return [yuvarla(dizi[round(i * adim)], 5) for i in range(n)]


def guvenli_url(u):
    return u if isinstance(u, str) and u.startswith(('http://', 'https://')) else ''


def liste_ve_detay(piyasa, eski_detay):
    coins, ayr = [], {}
    for m in piyasa:
        if not isinstance(m, dict) or not m.get('id') or m.get('current_price') is None:
            continue
        c24 = m.get('price_change_percentage_24h')
        coins.append({
            'id': m['id'], 's': str(m.get('symbol') or ''), 'n': str(m.get('name') or ''), 'i': str(m.get('image') or ''),
            'p': yuvarla(m['current_price'], 8), 'c': yuvarla(c24, 4) if c24 is not None else 0,
            'v': round(m.get('total_volume') or 0), 'm': round(m.get('market_cap') or 0), 'r': m.get('market_cap_rank') or 0,
        })
        if (m.get('market_cap_rank') or 999) <= DETAY_N + 40:   # stablecoin vb. elenince yeterli coin kalsın diye pay
            sp = (m.get('sparkline_in_7d') or {}).get('price') or []
            ayr[m['id']] = {
                'c7': yuvarla(m.get('price_change_percentage_7d_in_currency'), 4), 'fdv': m.get('fully_diluted_valuation'),
                'hi': yuvarla(m.get('high_24h'), 8), 'lo': yuvarla(m.get('low_24h'), 8),
                'ath': yuvarla(m.get('ath'), 8), 'ap': yuvarla(m.get('ath_change_percentage'), 4), 'ad': m.get('ath_date'),
                'ci': m.get('circulating_supply'), 'to': m.get('total_supply'), 'mx': m.get('max_supply'),
                'sp': seyrelt(sp, SPARK_N),
            }
    return coins, ayr


def bilgi_coz(j):
    L = (j or {}).get('links') or {}

    def dz(a, n):
        return [x for x in (a if isinstance(a, list) else []) if isinstance(x, str) and x][:n]
    tw = L.get('twitter_screen_name') or ''
    return {
        'site': [u for u in map(guvenli_url, dz(L.get('homepage'), 2)) if u],
        'white': guvenli_url(L.get('whitepaper')),
        'explorers': [u for u in map(guvenli_url, dz(L.get('blockchain_site'), 10)) if u],
        'github': guvenli_url((dz((L.get('repos_url') or {}).get('github'), 1) or [''])[0]),
        'algo': (j or {}).get('hashing_algorithm') or '',
        'cats': dz((j or {}).get('categories'), 4),
        'twitter': tw if tw.replace('_', '').isalnum() and len(tw) <= 30 else '',
        'reddit': guvenli_url(L.get('subreddit_url')),
        'forum': guvenli_url((dz(L.get('official_forum_url'), 1) or [''])[0]),
    }


def trend_coz(j):
    cikti = []
    for c in ((j or {}).get('coins') or [])[:TREND_N]:
        it = c.get('item') or {}
        d = it.get('data') or {}
        logo = it.get('small') or it.get('thumb') or ''
        ch = (d.get('price_change_percentage_24h') or {}).get('usd')
        cikti.append({
            'id': it.get('id'), 'sym': it.get('symbol'), 'name': it.get('name') or '', 'logo': logo if str(logo).startswith('https://') else '',
            'price': d.get('price') if isinstance(d.get('price'), (int, float)) else None,
            'ch': ch if isinstance(ch, (int, float)) else None,
        })
    return [x for x in cikti if x['id']]


def trend_zengin(trend):
    """Trend coinlerin piyasa değeri, hacim, sıra ve mini grafiğini TEK istekle (ids=...) ekler."""
    ids = [t['id'] for t in trend if t.get('id')]
    if not ids:
        return trend
    time.sleep(ARA)
    yol = '/coins/markets?vs_currency=usd&ids=%s&per_page=50&page=1&price_change_percentage=24h,7d&sparkline=true' % urllib.parse.quote(','.join(ids), safe=',')
    liste = al(yol)
    if not isinstance(liste, list):
        return trend
    by = {m.get('id'): m for m in liste if isinstance(m, dict)}
    for t in trend:
        m = by.get(t['id'])
        if not m:
            continue
        if m.get('current_price') is not None:
            t['price'] = yuvarla(m['current_price'], 8)
        c24 = m.get('price_change_percentage_24h')
        if c24 is not None:
            t['ch'] = yuvarla(c24, 4)
        t['mcap'] = round(m.get('market_cap') or 0)
        t['vol'] = round(m.get('total_volume') or 0)
        t['rank'] = m.get('market_cap_rank') or 0
        t['c7'] = yuvarla(m.get('price_change_percentage_7d_in_currency'), 4)
        t['sp'] = seyrelt(((m.get('sparkline_in_7d') or {}).get('price') or []), SPARK_N)
    return trend


def coin_sitemap(coins):
    """İlk 250 coin sayfasını arama motorları için site haritasına yazar (sitemap-coinler.xml)."""
    kok = os.path.dirname(VARLIK)
    bugun = time.strftime('%Y-%m-%d')
    satir = ''.join('  <url><loc>https://cryptomediam.com/coin.html?id=%s</loc><lastmod>%s</lastmod></url>\n' % (c['id'], bugun)
                    for c in coins if isinstance(c.get('id'), str) and c['id'].replace('-', '').replace('_', '').isalnum())
    govde = '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + satir + '</urlset>\n'
    yol = os.path.join(kok, 'sitemap-coinler.xml')
    try:
        with open(yol, encoding='utf-8') as f:
            if f.read().replace(bugun, '') == govde.replace(bugun, ''):
                return   # coin listesi değişmediyse dosyaya dokunma
    except OSError:
        pass
    with open(yol + '.tmp', 'w', encoding='utf-8') as f:
        f.write(govde)
    os.replace(yol + '.tmp', yol)


def calis():
    t0 = time.time()
    simdi = int(t0 * 1000)
    kredi = 0
    eski_mini = oku('piyasa-mini.js', 'CM_PIYASA') or {}
    eski_detay = oku('piyasa-detay.js', 'CM_DETAY') or {}

    print('Piyasa listesi (ilk 250)...')
    piyasa = al('/coins/markets?vs_currency=usd&order=market_cap_desc&per_page=250&page=1&price_change_percentage=24h,7d&sparkline=true')
    kredi += 1
    if not isinstance(piyasa, list) or len(piyasa) < 50:
        raise RuntimeError('Beklenmeyen liste yanıtı')
    coins, ayr = liste_ve_detay(piyasa, eski_detay)

    glob = eski_mini.get('global')
    g_at = eski_mini.get('gUpdated') or 0
    if simdi - g_at > GLOBAL_ARALIK * 1000 - 60000 or not glob:
        time.sleep(ARA)
        print('Toplam piyasa özeti...')
        try:
            g = (al('/global') or {}).get('data') or {}
            kredi += 1
            if g.get('total_market_cap'):
                glob = {
                    'mcap': g['total_market_cap'].get('usd'), 'vol': (g.get('total_volume') or {}).get('usd'),
                    'ch': g.get('market_cap_change_percentage_24h_usd'),
                    'btc': (g.get('market_cap_percentage') or {}).get('btc'), 'eth': (g.get('market_cap_percentage') or {}).get('eth'),
                }
                g_at = simdi
        except Exception as e:   # eski özet kalsın
            print('  özet alınamadı, eskisi korunuyor:', e)

    trend = eski_mini.get('trending') or []
    t_at = eski_mini.get('tUpdated') or 0
    if simdi - t_at > TREND_ARALIK * 1000 - 60000:
        time.sleep(ARA)
        print('Trend coinler...')
        try:
            yeni = trend_coz(al('/search/trending'))
            kredi += 1
            if yeni:
                try:
                    yeni = trend_zengin(yeni)
                    kredi += 1
                except Exception as e:
                    print('  trend ayrıntısı alınamadı:', e)
                trend, t_at = yeni, simdi
        except Exception as e:  # eski liste kalsın
            print('  trend alınamadı, eski liste korunuyor:', e)

    # coin bilgi bağlantıları: eksik olanlar önce, sonra haftadan eski olanlar; her çalışmada en fazla BILGI_RUN
    bilgi = dict(eski_detay.get('info') or {})
    detay_ids = [c['id'] for c in coins if c['id'] in ayr][:DETAY_N]
    hedef = detay_ids[:BILGI_N]
    sira = sorted(hedef, key=lambda i: (bilgi.get(i) or {}).get('t', 0))
    isler = [i for i in sira if simdi - (bilgi.get(i) or {}).get('t', 0) > BILGI_YENILE * 1000][:BILGI_RUN]
    for i in isler:
        time.sleep(ARA)
        print('Bilgi:', i)
        try:
            j = al('/coins/%s?localization=false&tickers=false&market_data=false&community_data=false&developer_data=false&sparkline=false' % urllib.parse.quote(i))
            kredi += 1
            b = bilgi_coz(j)
            b['t'] = simdi
            bilgi[i] = b
        except Exception as e:
            print('  alınamadı:', i, e)
            break
    bilgi = {i: bilgi[i] for i in bilgi if i in ayr and i in hedef}

    # yazım sırası: önce ayrıntı ve liste, en son mini (güncelleme damgası); biri başarısızsa eski dosyalar kalır
    detay = {i: ayr[i] for i in detay_ids}
    if not detay and (eski_detay.get('d') or {}):
        print('  UYARI: ayrıntı boş geldi, eski ayrıntılar korunuyor')
        detay = eski_detay['d']
    n1 = yaz('piyasa-detay.js', 'CM_DETAY', {'updated': simdi, 'd': detay, 'info': bilgi})
    n2 = yaz('piyasa-liste.js', 'CM_LISTE', {'updated': simdi, 'coins': coins})
    n3 = yaz('piyasa-mini.js', 'CM_PIYASA', {'updated': simdi, 'global': glob, 'gUpdated': g_at, 'trending': trend, 'tUpdated': t_at})
    try:
        coin_sitemap(coins)
    except Exception as e:
        print('  coin site haritası yazılamadı:', e)
    print('Tamam: %d coin · %d bilgi kaydı · %d kredi · dosyalar %.0f/%.0f/%.0f KB · %.0f sn' %
          (len(coins), len(bilgi), kredi, n1 / 1024, n2 / 1024, n3 / 1024, time.time() - t0))
    return kredi


def main():
    dongu = '--dongu' in sys.argv
    while True:
        bas = time.time()
        try:
            calis()
        except Exception as e:
            print('HATA (eski dosyalar korunuyor):', e)
        if not dongu:
            break
        bekle = max(60, ARALIK - (time.time() - bas))
        print('Sonraki güncelleme: %d dk sonra (Ctrl+C ile durdurun)' % (bekle // 60))
        try:
            time.sleep(bekle)
        except KeyboardInterrupt:
            break


if __name__ == '__main__':
    main()
