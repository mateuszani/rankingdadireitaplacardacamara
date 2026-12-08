"""Foto, contato e minibio de cada deputado, só com dados oficiais da Câmara.

Fontes:
- API de Dados Abertos (dadosabertos.camara.leg.br/api/v2/deputados/{id}): nome civil, sexo, nascimento,
  naturalidade, escolaridade, gabinete (prédio, sala, telefone, e-mail), redes sociais e site.
- Página oficial de biografia (camara.leg.br/deputados/{id}/biografia): profissões, mandatos na Câmara,
  mandatos fora da Câmara e cursos.
- Foto oficial (camara.leg.br/internet/deputado/bandep/{id}.jpg), guardada em tamanho leve em saida/f/{id}.jpg.

Não usamos CPF, filiação (nome dos pais) nem nada que não esteja nessas páginas. Se um dado falta, ele fica de fora.
Se a coleta de alguém falhar, o robô reaproveita o que já estava publicado; se nem isso existir, a ficha mostra as iniciais.
"""
import concurrent.futures as cf
import html as H
import io
import json
import os
import re
import time

import requests

BASE = "https://dadosabertos.camara.leg.br/api/v2"
C = "https://www.camara.leg.br"
S = requests.Session()
S.headers.update({"User-Agent": "placar-da-camara/1.0 (+https://github.com/mateuszani/rankingdadireitaplacardacamara)"})

MINUSC = {"da", "de", "do", "das", "dos", "e"}
ESC = {"superior": "ensino superior", "superior incompleto": "ensino superior incompleto", "médio": "ensino médio",
       "ensino médio": "ensino médio", "fundamental": "ensino fundamental", "pós-graduação": "pós-graduação"}
SIGLAS = {"PUC", "USP", "UFMG", "UFRJ", "FGV", "UNB", "UFPR", "UFRGS", "UFBA", "UFPE", "UFC", "UNICAMP", "UNESP", "MG", "SP", "RJ"}


def _get(url, js=False, tent=5):
    for k in range(tent):
        try:
            r = S.get(url, timeout=60, headers={"Accept": "application/json"} if js else None)
            if r.status_code == 200:
                return r.json() if js else r.text
            if r.status_code == 404:
                return None
        except Exception:
            pass
        time.sleep(3 * (k + 1))  # servidor ocupado (429) ou fora do ar: espera e tenta de novo
    return None


def nome_proprio(s):
    """'ADRIANA MIGUEL VENTURA' -> 'Adriana Miguel Ventura' (só troca maiúsculas, não muda o nome)."""
    out = []
    for k, w in enumerate(str(s or "").split()):
        lw = w.lower()
        out.append(lw if (k and lw in MINUSC) else lw[:1].upper() + lw[1:])
    return " ".join(out)


def _texto(h):
    h = re.sub(r"(?is)<(script|style).*?</\1>", " ", h)
    h = re.sub(r"<[^>]+>", "\n", h)
    h = H.unescape(h)
    return re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n", h))


def ler_biografia(h):
    """Campos da página oficial de biografia."""
    t = _texto(h)
    j = t.find("Proposições de Autoria")
    achados = [t.find(r) for r in ("Nome Civil:", "Nascimento:", "Profissões:", "Escolaridade:", "Mandatos (na Câmara") if t.find(r) >= 0]
    if not achados:
        return None
    i = min(achados)
    corpo = t[i:j if j > i else len(t)]
    k = t.find("Mandatos Externos:")
    ext = t[k:t.find("Comunicar erro", k)] if k > 0 else ""

    def campo(rot, txt=corpo):
        m = re.search(re.escape(rot) + r"\s*\n?\s*(.+?)\n", txt + "\n")
        return m.group(1).strip() if m else ""

    bio = {}
    prof = campo("Profissões:")
    if prof and "não declarad" not in prof.lower():
        bio["prof"] = [p.strip() for p in re.split(r"[,;]", prof) if p.strip()]
    mand = campo("Mandatos (na Câmara dos Deputados):")
    per = []
    for m in re.finditer(r"Deputado\(a\) Federal\s*-\s*(\(Constituinte\),\s*)?(\d{4})-(\d{4})", mand):
        per.append(f"{m.group(2)}-{m.group(3)}" + (" (Constituinte)" if m.group(1) else ""))
    if per:
        bio["mand"] = per
    if ext:
        linhas = []
        for ln in ext.split("\n")[1:]:
            ln = ln.strip()
            if not ln or ln.endswith(":"):
                break
            m = re.match(r"(.+?),\s*(.+?),\s*([A-Z]{2}),\s*Partido:\s*([^,]+),\s*Período:\s*(\d{4})\s*a\s*(\d{4})", ln)
            if m:
                linhas.append([m.group(1), m.group(2), m.group(3), m.group(4).strip(), m.group(5), m.group(6)])
        if linhas:
            bio["ext"] = linhas
    k = t.find("Estudos e Cursos Diversos:")
    if k > 0:
        cur = []
        for ln in t[k:].split("\n")[1:6]:
            ln = ln.strip().rstrip(".")
            if not ln or ln.endswith(":") or ln.startswith("Comunicar"):
                break
            cur.append(ln)
        if cur:
            bio["cur"] = cur[:3]
    return bio


def _tel(t):
    d = re.sub(r"\D", "", str(t or ""))
    if len(d) == 8:
        return f"(61) {d[:4]}-{d[4:]}"
    if len(d) == 10:
        return f"({d[:2]}) {d[2:6]}-{d[6:]}"
    return str(t or "").strip()


def _a(s, sexo):
    """'Vereador(a)' -> 'vereadora' ou 'vereador', conforme o sexo informado pela Câmara."""
    s = s.replace("(a)", "a" if sexo == "F" else "")
    return s[:1].lower() + s[1:]


def minibio(p):
    """Texto curto montado só com os campos oficiais que existem."""
    f = p.get("sx") == "F"
    partes = []
    nome = p.get("nc") or ""
    if p.get("dn") or p.get("nat"):
        s = f"{nome} nasceu" if nome else ("Nasceu" if not nome else "")
        if p.get("nat"):
            s += f" em {p['nat']}"
        if p.get("dn"):
            s += f", em {p['dn']}" if p.get("nat") else f" em {p['dn']}"
        partes.append(s + ".")
    elif nome:
        partes.append(f"Nome civil: {nome}.")
    prof = p.get("prof") or []
    if prof:
        s = ", ".join(prof[:-1]) + (" e " if len(prof) > 1 else "") + prof[-1]
        partes.append(s[:1].upper() + s[1:] + ".")
    if p.get("cur"):
        cur = [re.sub(r",\s*[^,]+,\s*[A-Z]{2}(,.*)?$", "", c).strip() for c in p["cur"]]
        partes.append("Formação: " + "; ".join(cur) + ".")
    elif p.get("esc"):
        partes.append("Escolaridade: " + ESC.get(p["esc"].strip().lower(), p["esc"].strip().lower()) + ".")
    if p.get("ext"):
        ex = [f"{_a(c, p.get('sx'))} em {mu} ({uf}) pelo {pa}, de {a} a {b}" for c, mu, uf, pa, a, b in p["ext"]]
        partes.append(("Antes, foi " if len(ex) == 1 else "Fora da Câmara, foi ") + "; ".join(ex) + ".")
    if p.get("mand"):
        n = len(p["mand"])
        cargo = "deputada federal" if f else "deputado federal"
        lst = p["mand"]
        per = lst[0] if n == 1 else ", ".join(lst[:-1]) + " e " + lst[-1]
        partes.append(f"Na Câmara, está no {n}º mandato de {cargo}: {per}." if n > 1 else f"Está no 1º mandato de {cargo} ({per}).")
    return " ".join(x for x in partes if x)


def um(i):
    d = _get(f"{BASE}/deputados/{i}", js=True)
    if not d:
        return i, None, None
    d = d["dados"]
    us = d.get("ultimoStatus") or {}
    g = us.get("gabinete") or {}
    p = {"sx": d.get("sexo") or ""}
    if d.get("nomeCivil"):
        p["nc"] = nome_proprio(d["nomeCivil"])
    if d.get("dataNascimento"):
        p["dn"] = "/".join(d["dataNascimento"][:10].split("-")[::-1])
    if d.get("municipioNascimento"):
        p["nat"] = d["municipioNascimento"] + (f" ({d['ufNascimento']})" if d.get("ufNascimento") else "")
    if d.get("escolaridade"):
        p["esc"] = d["escolaridade"]
    if g.get("telefone"):
        p["tel"] = _tel(g["telefone"])
    if g.get("email") or us.get("email"):
        p["em"] = (g.get("email") or us.get("email")).strip().lower()
    if g.get("sala"):
        p["gab"] = (f"Anexo {g['predio']}, " if str(g.get("predio") or "").isdigit() else "") + f"gabinete {g['sala']}" + (f", {g['andar']}º andar" if g.get("andar") else "")
    redes = [u.strip() for u in (d.get("redeSocial") or []) if str(u).strip().startswith("http")]
    if redes:
        p["rs"] = redes
    if d.get("urlWebsite") and str(d["urlWebsite"]).startswith("http"):
        p["ws"] = d["urlWebsite"].strip()
    h = _get(f"{C}/deputados/{i}/biografia")
    if h:
        b = ler_biografia(h)
        if b:
            p.update(b)
    p["bio"] = minibio(p)
    foto = None
    try:
        r = S.get(us.get("urlFoto") or f"{C}/internet/deputado/bandep/{i}.jpg", timeout=60)
        if r.status_code == 200 and r.headers.get("content-type", "").startswith("image"):
            foto = reduzir(r.content)
    except Exception:
        pass
    return i, p, foto


def reduzir(b, larg=240):
    """Foto oficial em versão leve (240 px de largura, JPEG)."""
    from PIL import Image
    im = Image.open(io.BytesIO(b)).convert("RGB")
    if im.width > larg:
        im = im.resize((larg, round(im.height * larg / im.width)), Image.LANCZOS)
    out = io.BytesIO()
    im.save(out, "JPEG", quality=80, optimize=True, progressive=True)
    return out.getvalue()


def gerar(saida, ids, site_url, log=print):
    """Grava saida/perfis.json e saida/f/{id}.jpg. Devolve (perfis, quantas fotos)."""
    os.makedirs(os.path.join(saida, "f"), exist_ok=True)
    ant = {}
    try:
        r = S.get(site_url + "perfis.json", timeout=60)
        if r.status_code == 200:
            ant = r.json()
    except Exception:
        pass
    P, nf, reap = {}, 0, 0
    with cf.ThreadPoolExecutor(6) as ex:
        for i, p, foto in ex.map(um, ids):
            if p is None and str(i) in ant:
                p = ant[str(i)]; reap += 1
            if p is not None:
                P[str(i)] = p
            dest = os.path.join(saida, "f", f"{i}.jpg")
            if foto is None:
                try:
                    r = S.get(site_url + f"f/{i}.jpg", timeout=60)
                    if r.status_code == 200 and r.headers.get("content-type", "").startswith("image"):
                        foto = r.content
                except Exception:
                    pass
            if foto:
                open(dest, "wb").write(foto); nf += 1
                if str(i) in P:
                    P[str(i)]["f"] = 1
    json.dump(P, open(os.path.join(saida, "perfis.json"), "w"), ensure_ascii=False, separators=(",", ":"))
    log(f"  perfis: {len(P)} de {len(ids)} ({reap} reaproveitados da versão publicada), {nf} fotos")
    return P, nf


if __name__ == "__main__":  # teste: python robo/perfis.py SAIDA id1 id2 ...
    import sys
    gerar(sys.argv[1], [int(x) for x in sys.argv[2:]], "https://mateuszani.github.io/rankingdadireitaplacardacamara/")
    print(json.dumps(json.load(open(os.path.join(sys.argv[1], "perfis.json"))), ensure_ascii=False, indent=1))
