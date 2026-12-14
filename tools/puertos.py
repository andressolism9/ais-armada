"""Descarga de OpenStreetMap los contornos de detalle de cada base y puerto
(línea de costa, ríos, dársenas, muelles y escolleras) y arma www/puertos.json.

Uso: python tools/puertos.py filtrado1.osm.pbf [filtrado2.osm.pbf ...]\n(GitHub Actions baja los extractos de Geofabrik y los filtra con osmium-tool)
Datos © colaboradores de OpenStreetMap, licencia ODbL.
"""
import json, math, re, sys, datetime
from shapely.geometry import LineString, Polygon, MultiPolygon, Point, box, mapping
from shapely.ops import unary_union, polygonize, linemerge
from shapely.validation import make_valid

import os
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def log(*a):
    print(*a, flush=True)


def ports():
    s = open(f'{ROOT}/www/index.html', encoding='utf8').read()
    i = s.index('const PORTS=['); j = s.index('];', i)
    out = []
    for m in re.finditer(r"\[\s*'((?:[^'\\]|\\.)*)'\s*,\s*(-?[\d.]+)\s*,\s*(-?[\d.]+)\s*,\s*([\d.]+)\s*,\s*'(\w+)'\s*\]", s[i:j]):
        n, la, lo, r, c = m.groups()
        out.append((n, float(la), float(lo), float(r), c))
    return out


def regions():
    regs = []
    for n, la, lo, r, c in ports():
        if c == 'ban' or (c == 'ant' and r == 0):
            continue  # bases aéreas y bases antárticas tierra adentro
        h = max(r, 2.5) + 1.5  # semilado en km
        dla = h / 111.0; dlo = h / (111.0 * math.cos(math.radians(la)))
        regs.append({'n': [n], 'b': [la - dla, lo - dlo, la + dla, lo + dlo]})
    # unir cajas que se tocan
    changed = True
    while changed:
        changed = False
        for a in range(len(regs)):
            for b in range(a + 1, len(regs)):
                A, B = regs[a]['b'], regs[b]['b']
                if A[0] <= B[2] and B[0] <= A[2] and A[1] <= B[3] and B[1] <= A[3]:
                    regs[a] = {'n': regs[a]['n'] + regs[b]['n'],
                               'b': [min(A[0], B[0]), min(A[1], B[1]), max(A[2], B[2]), max(A[3], B[3])]}
                    del regs[b]; changed = True; break
            if changed:
                break
    return regs


def coords(el):
    return [(p['lon'], p['lat']) for p in el.get('geometry', []) if p]


def area_of(el):
    """Polígono de un way cerrado o de una relación multipolígono."""
    if el['type'] == 'way':
        c = coords(el)
        if len(c) >= 4 and c[0] == c[-1]:
            return make_valid(Polygon(c))
        return None
    outs, ins = [], []
    for m in el.get('members', []):
        if m.get('type') != 'way' or not m.get('geometry'):
            continue
        c = [(p['lon'], p['lat']) for p in m['geometry'] if p]
        if len(c) >= 2:
            (ins if m.get('role') == 'inner' else outs).append(LineString(c))
    def rings(ls):
        if not ls:
            return None
        return unary_union([make_valid(p) for p in polygonize(unary_union(ls))])
    o = rings(outs)
    if o is None or o.is_empty:
        return None
    i = rings(ins)
    return o.difference(i) if i is not None and not i.is_empty else o


def sea_from_coast(coast, bb):
    """Caras del recuadro cortado por la costa; en OSM la tierra queda a la izquierda."""
    if not coast:
        return None
    lines = [LineString(c) for c in coast if len(c) >= 2]
    net = unary_union([l.intersection(bb) for l in lines] + [bb.boundary])
    segs = []
    for c in coast:
        for a, b in zip(c, c[1:]):
            if a != b:
                segs.append((a, b))
    water = []
    for face in polygonize(net):
        if face.area <= 0:
            continue
        p = face.representative_point()
        best, side = None, 0
        for a, b in segs:
            ax, ay = a; bx, by = b
            dx, dy = bx - ax, by - ay
            L2 = dx * dx + dy * dy
            t = max(0, min(1, ((p.x - ax) * dx + (p.y - ay) * dy) / L2))
            qx, qy = ax + t * dx, ay + t * dy
            d = (p.x - qx) ** 2 + (p.y - qy) ** 2
            if best is None or d < best - 1e-18:
                best = d; side = dx * (p.y - ay) - dy * (p.x - ax)
        if side < 0:
            water.append(face)
    return unary_union(water) if water else None


def rnd(geom, nd=5):
    def ring(r):
        out = []
        for x, y in r.coords:
            q = [round(x, nd), round(y, nd)]
            if not out or out[-1] != q:
                out.append(q)
        return out
    polys = []
    gs = getattr(geom, 'geoms', [geom])
    for g in gs:
        if isinstance(g, Polygon) and not g.is_empty and g.area > 2e-10:
            rs = [ring(g.exterior)] + [ring(i) for i in g.interiors if Polygon(i).area > 2e-10]
            if len(rs[0]) >= 4:
                polys.append(rs)
        elif hasattr(g, 'geoms'):
            polys += rnd(g, nd)
    return polys


def only_polys(g):
    if g is None or g.is_empty:
        return None
    if isinstance(g, (Polygon, MultiPolygon)):
        return g
    ps = [x for x in getattr(g, 'geoms', []) if isinstance(x, (Polygon, MultiPolygon))]
    return unary_union(ps) if ps else None


WATER = lambda t: (t.get('natural') == 'water' or t.get('waterway') in ('riverbank', 'dock', 'canal')
                   or t.get('landuse') in ('basin', 'reservoir'))
STRUCT = ('pier', 'breakwater', 'groyne', 'quay')


def load(pbfs, regs):
    """Lee los .pbf ya filtrados y guarda solo lo que toca alguna zona."""
    import osmium
    from shapely import wkb as W
    boxes = [box(r['b'][1], r['b'][0], r['b'][3], r['b'][2]) for r in regs]
    zone = unary_union(boxes)
    fab = osmium.geom.WKBFactory()
    D = {'coast': [], 'water': [], 'sa': [], 'sl': []}

    class H(osmium.SimpleHandler):
        def way(self, w):
            t = {k.k: k.v for k in w.tags}
            mm = t.get('man_made')
            if t.get('natural') != 'coastline' and mm not in STRUCT:
                return
            try:
                c = [(n.lon, n.lat) for n in w.nodes]
            except Exception:
                return
            if len(c) < 2:
                return
            l = LineString(c)
            if not l.intersects(zone):
                return
            if t.get('natural') == 'coastline':
                D['coast'].append(c)
            elif mm == 'quay' or c[0] != c[-1] or t.get('area') == 'no':
                D['sl'].append((mm, l))

        def area(self, a):
            t = {k.k: k.v for k in a.tags}
            isw = WATER(t)
            iss = t.get('man_made') in STRUCT and t.get('man_made') != 'quay'
            if not (isw or iss):
                return
            try:
                g = make_valid(W.loads(fab.create_multipolygon(a), hex=True))
            except Exception:
                return
            if g.is_empty or not g.intersects(zone):
                return
            g = g.intersection(zone)
            (D['water'] if isw else D['sa']).append(g)

    for f in pbfs:
        log('leyendo', f)
        H().apply_file(f, locations=True, idx='flex_mem')
    log('costa', len(D['coast']), 'agua', len(D['water']), 'estructuras', len(D['sa']), '+', len(D['sl']))
    return D


def build(reg, D):
    s, w, n, e = reg['b']
    bb = box(w, s, e, n)
    coast = [c for c in D['coast'] if LineString(c).intersects(bb)]
    waters = [g.intersection(bb) for g in D['water'] if g.intersects(bb)]
    piers_a = [g.intersection(bb) for g in D['sa'] if g.intersects(bb)]
    piers_l = [(k, l) for k, l in D['sl'] if l.intersects(bb)]
    if not coast and not waters:
        raise ValueError('sin costa ni agua en el recuadro')
    sea = sea_from_coast(coast, bb)
    water = unary_union([g for g in [sea] + waters if g is not None and not g.is_empty])
    water = only_polys(make_valid(water).intersection(bb)) if not water.is_empty else None
    land = bb if water is None else make_valid(bb.difference(water))
    k = 1 / 111000
    struct = [only_polys(p) for p in piers_a if only_polys(p) is not None]
    for kind, l in piers_l:
        if kind != 'quay':
            struct.append(l.buffer((4 if kind == 'pier' else 5) * k, cap_style=2, join_style=2))
    st = only_polys(make_valid(unary_union(struct)).intersection(bb)) if struct else None
    if st is not None:
        land = unary_union([land, st])
    land = only_polys(make_valid(land.simplify(1.2e-5, preserve_topology=True)))
    out = {'n': reg['n'], 'b': [round(x, 4) for x in reg['b']], 'land': rnd(land) if land else []}
    lines = []
    for kind, l in piers_l:
        if kind != 'quay':
            continue
        c = l.intersection(bb)
        for g in getattr(c, 'geoms', [c]):
            if isinstance(g, LineString) and len(g.coords) > 1:
                lines.append([[round(x, 5), round(y, 5)] for x, y in g.simplify(1e-5).coords])
    out['q'] = lines
    log(f"   costa {len(coast)}  agua {len(waters)}  muelles {len(piers_a)}+{len(piers_l)}  -> {sum(len(r) for p in out['land'] for r in p)} pts")
    return out


def save(res):
    doc = {'gen': datetime.date.today().isoformat(),
           'src': 'Datos © colaboradores de OpenStreetMap (ODbL)', 'areas': res}
    s = json.dumps(doc, ensure_ascii=False, separators=(',', ':'))
    open(f'{ROOT}/www/puertos.json', 'w', encoding='utf8').write(s)
    return len(s) // 1024


def main():
    regs = regions()
    D = load(sys.argv[1:], regs)
    res = []
    for i, r in enumerate(regs):
        log(f'[{i+1}/{len(regs)}]', ' + '.join(r['n']))
        try:
            res.append(build(r, D))
        except Exception as e:
            log('   ERROR', e)
    log('www/puertos.json', save(res), 'KB')
    if not res:
        sys.exit(1)


if __name__ == '__main__':
    main()
