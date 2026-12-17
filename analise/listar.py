"""Temporário: lista todas as votações nominais do plenário (2023-2026) para revisar as votações da Nota Nas Ruas."""
import json, os, sys, collections
import pandas as pd
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "robo"))
import baixar
ANOS = [2023, 2024, 2025, 2026]
D = "/tmp/dd"
def get(k, a):
    n = f"{k}-{a}.csv"; dest = os.path.join(D, n)
    baixar.arquivo(f"{baixar.BASE}/arquivos/{k}/csv/{n}", dest)
    return pd.read_csv(dest, sep=";", dtype=str, encoding="utf-8-sig")
vot = pd.concat([get("votacoes", a) for a in ANOS]); vv = pd.concat([get("votacoesVotos", a) for a in ANOS])
ori = pd.concat([get("votacoesOrientacoes", a) for a in ANOS])
try:
    vp = pd.concat([get("votacoesProposicoes", a) for a in ANOS])
except Exception as e:
    print("sem votacoesProposicoes", e); vp = pd.DataFrame(columns=["idVotacao"])
plen = vot[vot.siglaOrgao == "PLEN"].drop_duplicates("id").set_index("id")
vv = vv[vv.idVotacao.isin(plen.index)].copy(); vv["voto"] = vv.voto.fillna("-")
cnt = vv.groupby(["idVotacao", "deputado_siglaPartido", "voto"]).size()
tot = vv.groupby(["idVotacao", "voto"]).size()
def pos(i, p):
    try: c = cnt.loc[i, p]
    except KeyError: return ""
    s = int(c.get("Sim", 0)); n = int(c.get("Não", 0)) + int(c.get("Obstrução", 0))
    return "S" if s > n else ("N" if n > s else "=")
O = collections.defaultdict(dict)
for r in ori[ori.siglaOrgao == "PLEN"].itertuples():
    O[r.idVotacao][r.siglaBancada] = r.orientacao
P = collections.defaultdict(list)
cols = vp.columns.tolist(); print(cols)
for r in vp.to_dict("records"):
    sig = f"{r.get('proposicao_siglaTipo','')} {r.get('proposicao_numero','')}/{r.get('proposicao_ano','')}"
    P[r["idVotacao"]].append([sig, str(r.get("proposicao_ementa", ""))[:220]])
out = []
for i in sorted(set(vv.idVotacao), key=lambda i: plen.data[i]):
    t = tot.loc[i] if i in tot.index.get_level_values(0) else {}
    out.append({"id": i, "data": plen.data[i][:10], "desc": str(plen.descricao[i])[:400], "sim": int(t.get("Sim", 0)), "nao": int(t.get("Não", 0)),
                "PL": pos(i, "PL"), "PT": pos(i, "PT"), "NOVO": pos(i, "NOVO"), "gov": O[i].get("Governo", ""), "opo": O[i].get("Oposição", ""),
                "prop": P.get(i, [])[:4], "titulo": [str(x)[:160] for x in vp[vp.idVotacao == i].proposicao_titulo.unique()[:3]] if "proposicao_titulo" in vp else []})
os.makedirs("analise", exist_ok=True)
json.dump(out, open("analise/votacoes_camara.json", "w"), ensure_ascii=False)
print(len(out), "votações")
