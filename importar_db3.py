# Importa as placas ".db3" da comunidade (github.com/bizoonydb/new2, pasta DJI) para o
# viewer: grava digital_viewer/build/DRONE/<slug>.bvr e inclui a placa no boards.json.
#
# Apesar da extensao, o .db3 e um JSON (o formato do viewerdb3.html do mesmo repositorio):
#   meta{id,name}, bbox[x1,y1,x2,y2]  (coordenadas SVG, y para baixo)
#   equs{id: {name, value, bbox[x,y,w,h], pins[sid...]}}     <- pecas (nome quase sempre vazio)
#   pins{sid: {equ_id, nets[id], label, side, geom[cx,cy,x1,y1,x2,y2]}}
#   nets{id: {name}}       -3 = GND, -2 = "Empty" (pino sem ligacao), NET_<n> = malha sem nome
#   evg.primitives         ['d', id<0, path SVG] = silhueta de cada metade da placa
#   layers[]               cobre por camada (so Avata2 / Mavic4Pro / Mini5Pro) — NAO importado ainda
#
# Convencoes do .bvr que ja usamos (todas as placas DigitalBoard):
#   - as duas faces vem lado a lado e todos os pinos sao lado T (exceto Phantom 3, que
#     traz frente/verso sobrepostos: side 2 vira lado B);
#   - peca sem nome vira N<id> (igual as outras placas);
#   - malha sem nome vira Net<n> (bvr.canon / malhas.json / anotacoes dependem disso);
#   - escala: o lado maior da placa fica ~4000 unidades, como as demais.
#
# Uso:  python importar_db3.py            (todas as da pasta)
#       python importar_db3.py neo2       (so as que casarem com o trecho)
import os, re, sys, json, glob
from paths import BV

ORIGEM = os.path.join(BV, 'DigitalBoard', 'bizoonydb-2026-12')
BUILD = os.path.join(BV, 'digital_viewer', 'build')
DRONE = os.path.join(BUILD, 'DRONE')
LADO_MAIOR = 4000.0

# arquivo -> (slug, nome no hub).  O slug e a chave das medicoes na nuvem: nao renomear.
PLACAS = {
    'Air1-P03067':                    ('mavic-air1',      'DJI Mavic Air (P03067)'),
    'DJI_Avata2':                     ('avata2',          'DJI Avata 2'),
    'Filp-PP004357':                  ('flip',            'DJI Flip (PP004357)'),
    'Mavic4Pro-PP004607':             ('mavic4pro',       'DJI Mavic 4 Pro (PP004607)'),
    'MavicPro-AP':                    ('mavic-pro-ap',    'DJI Mavic Pro — placa AP'),
    'Mini5Pro':                       ('mini5pro',        'DJI Mini 5 Pro'),
    'Neo-pp004398-04':                ('neo',             'DJI Neo (PP004398.04)'),
    'Neo2':                           ('neo2',            'DJI Neo 2'),
    'phantom_3_pro_esc_center_board': ('phantom3pro-esc',    'DJI Phantom 3 Pro — ESC central'),
    'phantom_3_pro_flight_ctrl_boar': ('phantom3pro-fc',     'DJI Phantom 3 Pro — controladora de voo'),
    'phantom_3_pro_gimbal_top_board': ('phantom3pro-gimbal', 'DJI Phantom 3 Pro — gimbal (topo)'),
}

# slug -> modelo (grupo no hub e menu do topo do viewer). gen_modelos.py tambem le isto,
# porque estas placas nao tem pasta com .pcb em DRONES.
MODELO = {
    'mavic-air1': 'DJI Mavic Air', 'avata2': 'DJI Avata 2', 'flip': 'DJI Flip',
    'mavic4pro': 'DJI Mavic 4 Pro', 'mavic-pro-ap': 'DJI Mavic Pro', 'mini5pro': 'DJI Mini 5 Pro',
    'neo': 'DJI Neo', 'neo2': 'DJI Neo 2', 'phantom3pro-esc': 'DJI Phantom 3 Pro',
    'phantom3pro-fc': 'DJI Phantom 3 Pro', 'phantom3pro-gimbal': 'DJI Phantom 3 Pro',
}


def mesclar_modelos(modelos, de_placa, nomes):
    """Poe as placas importadas daqui em modelos/de_placa (estrutura do modelos.json)."""
    for slug, modelo in MODELO.items():
        if not os.path.exists(os.path.join(DRONE, slug + '.bvr')):
            continue
        m = modelos.setdefault(modelo, {'placas': [], 'arquivos': []})
        if not any(p.get('id') == slug for p in m['placas']):
            m['placas'].append({'nome': nomes.get(slug, slug), 'id': slug, 'foto': False})
        de_placa[slug] = modelo


# ---------------------------------------------------------------- caminho SVG -> pontos
_TOK = re.compile(r'[MmLlHhVvCcSsQqTtAaZz]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?')


def _bez(p0, p1, p2, p3, n=8):
    out = []
    for i in range(1, n + 1):
        t = i / n; u = 1 - t
        out.append((u**3*p0[0] + 3*u*u*t*p1[0] + 3*u*t*t*p2[0] + t**3*p3[0],
                    u**3*p0[1] + 3*u*u*t*p1[1] + 3*u*t*t*p2[1] + t**3*p3[1]))
    return out


def achatar(path):
    """Lista de sub-caminhos [(x,y),...] (curvas viram segmentos; arco vira reta)."""
    tk = _TOK.findall(path)
    subs, cur, i = [], [], 0
    x = y = sx = sy = 0.0
    cmd, ultc = None, None              # ultimo ponto de controle (para S/T)
    def num():
        nonlocal i
        v = float(tk[i]); i += 1; return v
    while i < len(tk):
        if tk[i].isalpha():
            cmd = tk[i]; i += 1
            if cmd in 'Zz':
                if cur: cur.append((sx, sy)); subs.append(cur); cur = []
                x, y = sx, sy; ultc = None
                continue
        rel = cmd.islower(); c = cmd.upper()
        ox, oy = (x, y) if rel else (0.0, 0.0)
        if c == 'M':
            if cur: subs.append(cur)
            x, y = ox + num(), oy + num(); sx, sy = x, y; cur = [(x, y)]
            cmd = 'l' if rel else 'L'; ultc = None
        elif c == 'L':
            x, y = ox + num(), oy + num(); cur.append((x, y)); ultc = None
        elif c == 'H':
            x = (x if rel else 0) + num(); cur.append((x, y)); ultc = None
        elif c == 'V':
            y = (y if rel else 0) + num(); cur.append((x, y)); ultc = None
        elif c == 'C':
            p1 = (ox + num(), oy + num()); p2 = (ox + num(), oy + num()); p3 = (ox + num(), oy + num())
            cur += _bez((x, y), p1, p2, p3); x, y = p3; ultc = p2
        elif c == 'S':
            p1 = (2*x - ultc[0], 2*y - ultc[1]) if ultc else (x, y)
            p2 = (ox + num(), oy + num()); p3 = (ox + num(), oy + num())
            cur += _bez((x, y), p1, p2, p3); x, y = p3; ultc = p2
        elif c == 'Q':
            q = (ox + num(), oy + num()); p3 = (ox + num(), oy + num())
            p1 = (x + 2/3*(q[0]-x), y + 2/3*(q[1]-y)); p2 = (p3[0] + 2/3*(q[0]-p3[0]), p3[1] + 2/3*(q[1]-p3[1]))
            cur += _bez((x, y), p1, p2, p3); x, y = p3; ultc = q
        elif c == 'T':
            q = (2*x - ultc[0], 2*y - ultc[1]) if ultc else (x, y)
            p3 = (ox + num(), oy + num())
            p1 = (x + 2/3*(q[0]-x), y + 2/3*(q[1]-y)); p2 = (p3[0] + 2/3*(q[0]-p3[0]), p3[1] + 2/3*(q[1]-p3[1]))
            cur += _bez((x, y), p1, p2, p3); x, y = p3; ultc = q
        elif c == 'A':
            for _ in range(5): num()
            x, y = ox + num(), oy + num(); cur.append((x, y)); ultc = None
        else:
            i += 1
    if cur: subs.append(cur)
    return subs


# ---------------------------------------------------------------- conversao
def nome_malha(n):
    if n is None:
        return 'NC'
    nome = (n.get('name') or '').strip()
    if n['id'] == -3 or nome.upper() == 'GND':
        return 'GND'
    if n['id'] == -2 or nome.lower() == 'empty' or not nome:
        return 'NC'
    m = re.fullmatch(r'NET_(\d+)', nome)
    if m:
        return 'Net' + m.group(1)
    return re.sub(r'\s+', '_', nome)


def converter(arq, slug):
    d = json.load(open(arq, encoding='utf-8'))
    x1, y1, x2, y2 = d['bbox']
    s = LADO_MAIOR / max(x2 - x1, y2 - y1)
    X = lambda x: (x - x1) * s
    Y = lambda y: (y2 - y) * s                       # SVG desce, .bvr sobe
    nets = {str(k): v for k, v in d['nets'].items()}

    # pinos por peca, na ordem do arquivo
    por_peca = {}
    for sid, p in d['pins'].items():
        if p.get('geom'):                            # 2 pinos do Neo2 vem sem posicao
            por_peca.setdefault(str(p['equ_id']), []).append(p)
    # Phantom: sem metades lado a lado; frente e verso vem sobrepostos, side 1 / side 2
    dupla = not d.get('blocks') and {p['side'] for p in d['pins'].values()} >= {1, 2}
    lado_de = lambda p: 'B' if dupla and p['side'] == 2 else 'T'
    usados, linhas = set(), ['BVRAW_FORMAT_3', '']
    npecas = npinos = 0
    for eid, pinos in sorted(por_peca.items(), key=lambda kv: int(kv[0]) if kv[0].lstrip('-').isdigit() else 0):
        e = d['equs'].get(eid, {})
        nome = re.sub(r'\s+', '_', (e.get('name') or '').strip()) or 'N' + eid
        if nome in usados:
            nome = f'{nome}_{eid}'
        usados.add(nome)
        cx = [X(p['geom'][0]) for p in pinos]; cy = [Y(p['geom'][1]) for p in pinos]
        r = [max(abs(p['geom'][4] - p['geom'][2]), abs(p['geom'][5] - p['geom'][3])) * s / 2 for p in pinos]
        a, b = min(c - q for c, q in zip(cx, r)), max(c + q for c, q in zip(cx, r))
        c_, d_ = min(c - q for c, q in zip(cy, r)), max(c + q for c, q in zip(cy, r))
        linhas += [f'PART_NAME {nome}', f'   PART_SIDE {lado_de(pinos[0])}', '   PART_ORIGIN 0.000 0.000',
                   '   PART_MOUNT SMD', f'   PART_PACKAGE {re.sub(r"[^A-Za-z0-9_.-]", "", e.get("value") or "") or "-"}',
                   f'   PART_OUTLINE_RELATIVE {a:.3f} {c_:.3f} {a:.3f} {d_:.3f} {a:.3f} {c_:.3f} {b:.3f} {c_:.3f} '
                   f'{b:.3f} {c_:.3f} {b:.3f} {d_:.3f} {a:.3f} {d_:.3f} {b:.3f} {d_:.3f}', '']
        for k, p in enumerate(pinos, 1):
            g = p['geom']
            w = abs(g[4] - g[2]) * s / 2; h = abs(g[5] - g[3]) * s / 2
            rotulo = re.sub(r'\s+', '_', (p.get('label') or '').strip()) or str(k)
            malha = nome_malha(nets.get(str(p['nets'][0]))) if p.get('nets') else 'NC'
            linhas += [f'   PIN_ID {nome}-{k}', f'      PIN_NUMBER {k}', f'      PIN_NAME {rotulo}',
                       f'      PIN_SIDE {lado_de(p)}', f'      PIN_ORIGIN {X(g[0]):.3f} {Y(g[1]):.3f}',
                       f'      PIN_RADIUS {max(min(w, h), 1.0):.3f}', f'      PIN_NET {malha}',
                       '      PIN_TYPE SMD', '      PIN_TYPE COMPONENT', '      PIN_COMMENT ',
                       f'      PIN_OUTLINE_RELATIVE {w:.3f} {-h:.3f} {w:.3f} {h:.3f} {-w:.3f} {h:.3f} {-w:.3f} {-h:.3f}',
                       '   PIN_END', '']
            npinos += 1
        linhas += ['PART_END', '', '']
        npecas += 1

    # contorno: silhuetas (ids negativos) emendadas numa lista de pontos so
    pts = []
    for p in d.get('evg', {}).get('primitives', []):
        if p[0] == 'd' and isinstance(p[1], (int, float)) and p[1] < 0:
            for sub in achatar(p[2]):
                pts += [f'{X(x):.3f} {Y(y):.3f}' for x, y in sub]
    if not pts:                                       # sem silhueta: a caixa da placa
        w, h = X(x2), Y(y1)
        pts = ['0 0', f'{w:.3f} 0', f'{w:.3f} {h:.3f}', f'0 {h:.3f}', '0 0']
    linhas.append('OUTLINE_SEGMENTED ' + ' '.join(pts))
    os.makedirs(DRONE, exist_ok=True)
    with open(os.path.join(DRONE, slug + '.bvr'), 'w', encoding='utf-8', newline='\n') as f:
        f.write('\n'.join(linhas) + '\n')
    return npecas, npinos, len({nome_malha(n) for n in nets.values()})


def registrar(novas):
    """Inclui as placas novas no boards.json (sem mexer nas que ja estao)."""
    bj = os.path.join(BUILD, 'boards.json')
    lista = json.load(open(bj, encoding='utf-8'))
    ids = {b['id'] for b in lista}
    for slug, nome in novas:
        if slug not in ids:
            lista.append({'id': slug, 'name': nome, 'borda': False, 'foto': False})
    with open(bj, 'w', encoding='utf-8') as f:
        json.dump(lista, f, ensure_ascii=False, indent=1)
    mj = os.path.join(BUILD, 'modelos.json')
    ix = json.load(open(mj, encoding='utf-8'))
    mesclar_modelos(ix['modelos'], ix['de_placa'], dict(novas))
    with open(mj, 'w', encoding='utf-8') as f:
        json.dump(ix, f, ensure_ascii=False, indent=0)


def main():
    filtro = sys.argv[1].lower() if len(sys.argv) > 1 else ''
    novas = []
    for arq in sorted(glob.glob(os.path.join(ORIGEM, '*.db3'))):
        base = os.path.basename(arq)[:-4]
        if base not in PLACAS:
            print(f'{base}: sem slug em PLACAS — pulado'); continue
        slug, nome = PLACAS[base]
        if filtro and filtro not in slug and filtro not in base.lower():
            continue
        np_, npi, nm = converter(arq, slug)
        print(f'{slug:20} {np_:5} pecas {npi:6} pinos {nm:5} malhas')
        novas.append((slug, nome))
    registrar(novas)


if __name__ == '__main__':
    main()
