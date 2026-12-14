"""Descarga datos de apoyo para el visor (corre en GitHub Actions, que tiene internet abierto):
 - foto de cada unidad (Wikipedia en español / Wikimedia Commons) con autor y licencia
 - texto de la ficha (artículo de Wikipedia y página oficial de argentina.gob.ar)
 - límites marítimos argentinos (Marine Regions: 12 mn, 24 mn, ZEE y plataforma extendida)
Todo queda en data/ para procesarlo después."""
import json, os, re, time, html, urllib.parse, urllib.request
from io import BytesIO

UA = {'User-Agent': 'ais-armada/1.0 (uso personal; https://github.com/andressolism9/ais-armada)'}
os.makedirs('data/fotos', exist_ok=True); os.makedirs('data/wiki', exist_ok=True)
os.makedirs('data/oficial', exist_ok=True); os.makedirs('data/limites', exist_ok=True)
log = open('data/log.txt', 'w')
def L(*a):
    s = ' '.join(str(x) for x in a); print(s); log.write(s + '\n'); log.flush()

def get(url, raw=False, tries=3):
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=90) as r:
                b = r.read()
                return b if raw else b.decode('utf-8', 'replace')
        except Exception as e:
            L('  error', url[:120], e); time.sleep(3 + 4 * i)
    return None

def wapi(params, host='es.wikipedia.org'):
    params = dict(params, format='json', formatversion='2')
    t = get(f'https://{host}/w/api.php?' + urllib.parse.urlencode(params))
    return json.loads(t) if t else {}

def strip(h):
    h = re.sub(r'(?is)<(script|style|nav|header|footer)[^>]*>.*?</\1>', ' ', h)
    h = re.sub(r'(?i)<br\s*/?>|</(p|li|tr|h\d|div)>', '\n', h)
    h = re.sub(r'<[^>]+>', ' ', h)
    h = html.unescape(h)
    return re.sub(r'[ \t\xa0]+', ' ', re.sub(r'\n\s*\n+', '\n', h)).strip()

from PIL import Image

unidades = json.load(open('scripts/unidades.json'))
fotos = {}
for u in unidades:
    q = f'ARA {u["nombre"]} {u["casco"] or ""}'.strip()
    L('==', u['id'], q)
    s = wapi({'action': 'query', 'list': 'search', 'srsearch': q, 'srlimit': 5})
    hits = [h['title'] for h in s.get('query', {}).get('search', [])]
    title = next((t for t in hits if u['nombre'].split()[0].lower() in t.lower() and 'ARA' in t), hits[0] if hits else None)
    L('  artículo:', title)
    if not title:
        continue
    p = wapi({'action': 'query', 'titles': title, 'prop': 'pageimages|info', 'piprop': 'thumbnail|name', 'pithumbsize': 900, 'inprop': 'url'})
    pg = (p.get('query', {}).get('pages') or [{}])[0]
    wt = wapi({'action': 'parse', 'page': title, 'prop': 'wikitext'})
    txt = wt.get('parse', {}).get('wikitext', '')
    open(f'data/wiki/{u["id"]}.txt', 'w').write(f'# {title}\n# {pg.get("fullurl","")}\n' + txt)
    th, name = pg.get('thumbnail', {}).get('source'), pg.get('pageimage')
    if not th:
        L('  sin foto'); continue
    b = get(th, raw=True)
    if not b:
        continue
    try:
        im = Image.open(BytesIO(b)).convert('RGB'); im.thumbnail((720, 720))
        im.save(f'data/fotos/{u["id"]}.jpg', quality=78, optimize=True)
    except Exception as e:
        L('  imagen inválida', e); continue
    meta = wapi({'action': 'query', 'titles': 'File:' + name, 'prop': 'imageinfo', 'iiprop': 'extmetadata|url'}, host='commons.wikimedia.org')
    ii = ((meta.get('query', {}).get('pages') or [{}])[0].get('imageinfo') or [{}])[0]
    em = ii.get('extmetadata', {})
    val = lambda k: strip(em.get(k, {}).get('value', '')) if em.get(k) else ''
    fotos[u['id']] = {'archivo': f'{u["id"]}.jpg', 'commons': ii.get('descriptionurl') or f'https://commons.wikimedia.org/wiki/File:{name}',
                      'autor': val('Artist')[:120], 'licencia': val('LicenseShortName'), 'articulo': pg.get('fullurl', '')}
    L('  foto ok', fotos[u['id']]['licencia'], fotos[u['id']]['autor'])
    time.sleep(0.5)
json.dump(fotos, open('data/fotos.json', 'w'), ensure_ascii=False, indent=1)

# páginas oficiales de las unidades
cats = ['https://www.argentina.gob.ar/destructores', 'https://www.argentina.gob.ar/armada/superficie/unidades/corbetas-tipo-meko-140',
        'https://www.argentina.gob.ar/armada/superficie/unidades/avisos', 'https://www.argentina.gob.ar/buques-multiproposito',
        'https://www.argentina.gob.ar/armada/superficie/unidades/lanchas-rapidas', 'https://www.argentina.gob.ar/armada/superficie/unidades/buque-logistico',
        'https://www.argentina.gob.ar/armada/superficie/unidades/rompehielos', 'https://www.argentina.gob.ar/transportes-multiproposito',
        'https://www.argentina.gob.ar/armada/superficie/unidades/buques-oceanograficos', 'https://www.argentina.gob.ar/armada/superficie/unidades/patrullero',
        'https://www.argentina.gob.ar/armada/superficie/unidades/buque-escuela']
links = set()
for c in cats:
    h = get(c); time.sleep(2)
    if not h:
        continue
    open('data/oficial/_' + c.rstrip('/').split('/')[-1] + '.txt', 'w').write(strip(h))
    for m in re.finditer(r'href="(/[^"#?]+)"', h):
        path = m.group(1)
        if re.search(r'(armada|unidades|destructor|corbeta|aviso|patrullero|lancha|multiproposito|transporte|rompehielos|oceanografico|libertad|buque)', path) and path.count('/') >= 2 and not path.startswith('/armada/superficie/unidades$'):
            links.add('https://www.argentina.gob.ar' + path)
L('links oficiales', len(links))
for url in sorted(links):
    if url in cats or url.endswith(('/unidades', '/superficie', '/armada')):
        continue
    h = get(url); time.sleep(2)
    if not h:
        continue
    t = strip(h)
    if 'ARA' not in t:
        continue
    open('data/oficial/' + re.sub(r'[^a-z0-9-]+', '_', url.split('argentina.gob.ar/')[1].lower())[:80] + '.txt', 'w').write(url + '\n' + t)

# límites marítimos (Marine Regions)
base = 'https://geo.vliz.be/geoserver/MarineRegions/wfs?'
cql = "sovereign1='Argentina' OR sovereign2='Argentina' OR sovereign3='Argentina'"
for layer in ['eez', 'eez_12nm', 'eez_24nm', 'eez_boundaries', 'ecs']:
    q = {'service': 'WFS', 'version': '1.0.0', 'request': 'GetFeature', 'typeName': f'MarineRegions:{layer}', 'outputFormat': 'application/json'}
    if layer in ('eez_12nm', 'eez_24nm'):
        q['bbox'] = '-80,-82,-20,-18'
    elif layer == 'eez_boundaries':
        q['CQL_FILTER'] = "sovereign1='Argentina' OR sovereign2='Argentina'"
    elif layer == 'ecs':
        q['CQL_FILTER'] = "sovereign1='Argentina'"
    else:
        q['CQL_FILTER'] = cql
    if 'bbox' in q:
        t = get(base + urllib.parse.urlencode(q))
        try:
            g = json.loads(t)
            g['features'] = [f for f in g.get('features', []) if 'Argentin' in json.dumps(f.get('properties', {}))]
            t = json.dumps(g)
        except Exception as e:
            L('límite', layer, 'falló', (t or '')[:600]); continue
        open(f'data/limites/{layer}.geojson', 'w').write(t); L('límite', layer, len(g['features']), 'features'); continue
    t = get(base + urllib.parse.urlencode(q))
    if t and t.lstrip().startswith('{'):
        open(f'data/limites/{layer}.geojson', 'w').write(t)
        try:
            L('límite', layer, len(json.loads(t).get('features', [])), 'features')
        except Exception as e:
            L('límite', layer, 'json inválido', e)
    else:
        L('límite', layer, 'falló', (t or '')[:600])
L('fin')
