"""
Coautoria científica Brasil–China: dados da seção "Ciência em parceria" da página inicial.

Lê as tabelas do OpenAlex em exploratory/openalex/ (geradas por analysis/openalex_br_cn.py) e a
malha municipal do IBGE (exploratory/instituições GIS/), não versionadas, e grava:
  src/data/br-china-science.json        números do texto e trabalhos por ano e área (vai na página)
  src/data/br-china-institutions.json   instituições brasileiras com localização, áreas e parceiros
                                        chineses (carregado só quando o mapa aparece)

Critérios
  - Trabalho Brasil–China: ao menos uma instituição de afiliação no Brasil e uma na China.
  - Só trabalhos com até 100 autores: acima disso são quase sempre consórcios (física de
    partículas, ensaios clínicos), em que basta um brasileiro e um chinês entre centenas.
  - Área: o campo ("field") do tópico principal que o OpenAlex atribui ao trabalho.
  - Instituições como o OpenAlex as registra: unidades com registro próprio (institutos da USP,
    centros da Embrapa, INPE) aparecem separadas da instituição-mãe, cada uma no seu endereço.
  - Localização: coordenadas do OpenAlex, conferidas com a malha municipal do IBGE (município e
    estado vêm do polígono em que o ponto cai). Os pontos que caíam em lugar errado estão
    corrigidos em FIXES, pela sede (Censo da Educação Superior 2025 ou a própria instituição).

Uso:  python analysis/br_china_science.py   (a partir da raiz do repositório)
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import geopandas as gpd
import pandas as pd

sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "exploratory" / "openalex"
SHP = ROOT / "exploratory" / "instituições GIS" / "BR_Municipios_2024.shp"
OUT = ROOT / "src" / "data" / "br-china-science.json"
OUT_INST = ROOT / "src" / "data" / "br-china-institutions.json"
MAX_AUTHORS = 100
FIRST, LAST_FULL, LAST = 2005, 2025, 2026  # LAST é parcial
N_FIELDS = 6        # áreas no gráfico por ano (o resto vai para "Outras áreas")
N_RADAR = 11        # áreas nos eixos do radar
N_PARTNERS = 24     # parceiros chineses por instituição, no gráfico de bolhas
SC = "SC"

# pontos do OpenAlex em lugar errado → município da sede (nome, UF)
FIXES = {
    "I4210094853": ("Brasília", "DF"),        # Centro Universitário Euroamericano: ponto no México
    "I1342477950": ("Brasília", "DF"),        # Banco Central: ponto em Ilhéus
    "I4210123373": ("São Gonçalo", "RJ"),     # Universidade Salgado de Oliveira: ponto em Curvelo (MG)
    "I4210135429": ("Araxá", "MG"),           # CBMM: ponto no escritório de São Paulo
    "I4210123965": ("Rio de Janeiro", "RJ"),  # Universidade Veiga de Almeida: ponto no campus de Cabo Frio
    "I4210135669": ("Belo Horizonte", "MG"),  # Centro Universitário Una: ponto no campus de Betim
}

FIELDS_PT = {
    "Medicine": "Medicina",
    "Physics and Astronomy": "Física e astronomia",
    "Engineering": "Engenharias",
    "Agricultural and Biological Sciences": "Ciências agrárias e biológicas",
    "Environmental Science": "Ciências ambientais",
    "Biochemistry, Genetics and Molecular Biology": "Bioquímica e genética",
    "Earth and Planetary Sciences": "Ciências da Terra",
    "Materials Science": "Ciência dos materiais",
    "Computer Science": "Computação",
    "Mathematics": "Matemática",
    "Chemistry": "Química",
    "Social Sciences": "Ciências sociais",
    "Immunology and Microbiology": "Imunologia e microbiologia",
    "Neuroscience": "Neurociência",
    "Energy": "Energia",
    "Chemical Engineering": "Engenharia química",
}
PROVINCES_PT = {"Beijing": "Pequim", "Shanghai": "Xangai", "Inner Mongolia": "Mongólia Interior", "Tibet": "Tibete"}
# macrorregiões, as mesmas de analysis/sc_china.py (seção 3)
REGION = {
    **{p: "Leste" for p in ["Pequim", "Tianjin", "Hebei", "Xangai", "Jiangsu", "Zhejiang", "Fujian", "Shandong", "Guangdong", "Hainan"]},
    **{p: "Centro" for p in ["Shanxi", "Anhui", "Jiangxi", "Henan", "Hubei", "Hunan"]},
    **{p: "Nordeste" for p in ["Liaoning", "Jilin", "Heilongjiang"]},
    **{p: "Oeste" for p in ["Mongólia Interior", "Guangxi", "Chongqing", "Sichuan", "Guizhou", "Yunnan", "Tibete", "Shaanxi",
                            "Gansu", "Qinghai", "Ningxia", "Xinjiang"]},
    "Hong Kong": "Hong Kong e Macau", "Macau": "Hong Kong e Macau",
}

works = pd.read_parquet(SRC / "works.parquet")
inst = pd.read_parquet(SRC / "institutions.parquet").set_index("institution_id")
pairs = pd.read_parquet(SRC / "inst_pairs.parquet")

w = works[(works.n_autores <= MAX_AUTHORS) & works.ano.between(2000, LAST)].copy()
p = pairs[pairs.work_id.isin(w.work_id)].copy()

# --- localização das instituições brasileiras: ponto → município do IBGE
mun = gpd.read_file(SHP, columns=["CD_MUN", "NM_MUN", "SIGLA_UF"])
br = inst.loc[sorted(p.inst_br.unique())].copy()
seat = mun.set_index(["NM_MUN", "SIGLA_UF"]).geometry.representative_point().to_crs("EPSG:4326")
for iid, key in FIXES.items():
    if iid in br.index:
        br.loc[iid, ["lon", "lat"]] = seat[key].x, seat[key].y
pts = gpd.GeoDataFrame(br, geometry=gpd.points_from_xy(br.lon, br.lat), crs="EPSG:4326").to_crs(mun.crs)
br = gpd.sjoin(pts, mun, how="left", predicate="within").drop(columns=["geometry", "index_right"])
outside = br[br.CD_MUN.isna()]
assert outside.empty, f"fora do Brasil: {outside.instituicao.tolist()}"
uf_of = br.SIGLA_UF

p["provincia"] = p.inst_cn.map(inst.regiao).replace(PROVINCES_PT)
sc_works = set(p.loc[p.inst_br.map(uf_of) == SC, "work_id"])
w["sc"] = w.work_id.isin(sc_works)
for f in w.area.value_counts().index[:N_RADAR]:
    assert f in FIELDS_PT, f"traduzir: {f}"

# --- trabalhos por ano e área (as maiores áreas no total; o resto em "Outras áreas")
top_fields = w.area.value_counts().index[:N_FIELDS].tolist()
w["campo"] = w.area.where(w.area.isin(top_fields)).map(FIELDS_PT).fillna("Outras áreas")
fields = [FIELDS_PT[f] for f in top_fields] + ["Outras áreas"]
years = list(range(FIRST, LAST + 1))


def by_year(df):
    t = df[df.ano >= FIRST].groupby(["campo", "ano"]).size().unstack(fill_value=0)
    t = t.reindex(index=fields, columns=years, fill_value=0)
    return [{"name": f, "values": [int(v) for v in t.loc[f]]} for f in fields]


# --- instituições: trabalhos, áreas (radar) e parceiros chineses (bolhas)
radar = w.area.value_counts().index[:N_RADAR].tolist()
area = w.set_index("work_id").area
wi = p[["work_id", "inst_br"]].drop_duplicates()
n_works = wi.groupby("inst_br").size()
field_counts = (wi.assign(area=wi.work_id.map(area)).query("area in @radar")
                .groupby(["inst_br", "area"]).size().unstack(fill_value=0).reindex(columns=radar, fill_value=0))
partners = p.groupby(["inst_br", "inst_cn"]).work_id.nunique().rename("n").reset_index()
partners = partners.sort_values(["inst_br", "n"], ascending=[True, False]).groupby("inst_br").head(N_PARTNERS)
cn_ids = sorted(partners.inst_cn.unique(), key=lambda i: inst.loc[i, "instituicao"])
cn_index = {i: k for k, i in enumerate(cn_ids)}
partner_lists = partners.groupby("inst_br").apply(lambda g: [[cn_index[c], int(n)] for c, n in zip(g.inst_cn, g.n)],
                                                  include_groups=False)

rows = []
for iid in n_works.sort_values(ascending=False).index:
    r = br.loc[iid]
    rows.append({
        "name": r.instituicao,
        "city": r.NM_MUN,
        "uf": r.SIGLA_UF,
        "lon": round(float(r.lon), 4),
        "lat": round(float(r.lat), 4),
        "n": int(n_works[iid]),
        "fields": [int(v) for v in field_counts.loc[iid]] if iid in field_counts.index else [0] * len(radar),
        "partners": partner_lists.get(iid, []),
    })
all_fields = w[w.area.isin(radar)].area.value_counts().reindex(radar)
institutions = {
    "fields": [FIELDS_PT[f] for f in radar],
    "brazil": {"n": int(len(w)), "fields": [int(v) for v in all_fields]},
    "cn": [{"name": inst.loc[i, "instituicao"], "prov": prov, "region": REGION.get(prov, "Sem localização")}
           for i in cn_ids
           for prov in [None if pd.isna(inst.loc[i, "regiao"]) else PROVINCES_PT.get(inst.loc[i, "regiao"], inst.loc[i, "regiao"])]],
    "institutions": rows,
}
OUT_INST.write_text(json.dumps(institutions, ensure_ascii=False, separators=(",", ":"), allow_nan=False), encoding="utf-8")


# --- números do texto
def top(series, n):
    return [{"name": k, "value": int(v)} for k, v in series.nlargest(n).items()]


name = inst.instituicao
year_n = w.groupby("ano").size()
pair_n = p.groupby(["inst_br", "inst_cn"]).work_id.nunique()
(ib, ic), n_pair = pair_n.idxmax(), int(pair_n.max())
psc = p[p.work_id.isin(sc_works)]
field_share = w[w.ano.between(LAST_FULL - 4, LAST_FULL)].campo.value_counts(normalize=True).drop("Outras áreas")
prov_share = p.dropna(subset=["provincia"]).groupby("provincia").peso.sum().sort_values(ascending=False)

data = {
    "years": years,
    "lastFull": LAST_FULL,
    "partialThrough": str(works[works.ano == LAST].data.max())[:7],
    "fields": {"brasil": by_year(w), "sc": by_year(w[w.sc])},
    "kpis": {
        "total": int(len(w)),
        "lastYear": int(year_n[LAST_FULL]),
        "growth10y": round(float(year_n[LAST_FULL] / year_n[LAST_FULL - 10]), 2),
        "consortia": int(((works.n_autores > MAX_AUTHORS) & works.ano.between(2000, LAST)).sum()),
        "top10": round(float(w.top_10pct.fillna(False).mean()), 3),
        "scTotal": int(w.sc.sum()),
        "scShare": round(float(w.sc.mean()), 3),
        "scLastYear": int(w[w.sc & (w.ano == LAST_FULL)].shape[0]),
        "topFieldShare": {"name": field_share.index[0], "share": round(float(field_share.iloc[0]), 3)},
        "topPair": {"br": name[ib], "cn": name[ic], "works": n_pair},
        "scInstitutions": top(psc[psc.inst_br.map(uf_of) == SC].groupby("inst_br").work_id.nunique().rename(index=name), 3),
        "scPartners": top(psc.groupby("inst_cn").work_id.nunique().rename(index=name), 3),
        "topProvinces": prov_share.index[:3].tolist(),
        "institutionsBr": int(len(rows)),
        "fixedLocations": len(FIXES),
    },
}
OUT.write_text(json.dumps(data, ensure_ascii=False, indent=1, allow_nan=False), encoding="utf-8")
print(json.dumps(data["kpis"], ensure_ascii=False, indent=1))
print("radar:", institutions["fields"])
print(f"{len(rows)} instituições brasileiras, {len(cn_ids)} parceiras chinesas;",
      f"{OUT_INST.stat().st_size / 1e3:.0f} kB e {OUT.stat().st_size / 1e3:.0f} kB")
