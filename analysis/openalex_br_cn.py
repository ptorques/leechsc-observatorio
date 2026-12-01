"""Coautoria Brasil–China no OpenAlex: trabalhos com ao menos uma instituição brasileira e uma chinesa.

Saída em exploratory/openalex/:
  raw/windows/            registros brutos da API, uma janela de datas por arquivo
  raw/full/               registro completo dos trabalhos cuja lista de autores a listagem corta em 100
  raw/institutions.jsonl.gz
                          (raw/ é cache: reexecutar não consulta de novo; apague para atualizar)
  works.parquet           um trabalho por linha: ano, tipo, periódico, acesso aberto, citações, FWCI,
                          área principal (tópico → subárea → área → domínio), nº de autores e países, resumo
  authorships.parquet     autor × instituição × trabalho (autor sem instituição aparece com instituição vazia)
  institutions.parquet    instituições citadas, com cidade/estado/província (geo do OpenAlex)
  topics.parquet          até 3 tópicos por trabalho, com escore
  keywords.parquet, funders.parquet, awards.parquet, sdgs.parquet
  inst_pairs.parquet      pares instituição brasileira × chinesa por trabalho (rede de colaboração);
                          `peso` = 1/(nº BR × nº CN) no trabalho, para contagem fracionária

Notas:
- O critério é o país da instituição de afiliação, não a nacionalidade do autor.
- Artigos de grandes consórcios (física de partículas, medicina) têm centenas de autores e entram
  porque basta um brasileiro e um chinês entre eles: use `n_autores` para separá-los.
- A listagem da API corta a lista de autores em 100; esses trabalhos (~22%, quase todos de
  consórcios) são buscados um a um, o que não consome o orçamento diário.
- Sem chave de API, o OpenAlex dá um orçamento diário compartilhado por IP (~1000 requisições).
  Defina OPENALEX_API_KEY para usar uma chave.
"""
import gzip
import json
import os
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "exploratory" / "openalex"
RAW = OUT / "raw"
RAW.mkdir(parents=True, exist_ok=True)

API = "https://api.openalex.org"
KEY = os.environ.get("OPENALEX_API_KEY")
FILTER = "institutions.country_code:BR,institutions.country_code:CN"
SELECT = ",".join([
    "id", "doi", "title", "publication_year", "publication_date", "language", "type", "primary_location",
    "open_access", "authorships", "is_authors_truncated", "countries_distinct_count",
    "institutions_distinct_count", "corresponding_author_ids", "corresponding_institution_ids", "fwci",
    "cited_by_count", "citation_normalized_percentile", "biblio", "is_retracted", "primary_topic", "topics",
    "keywords", "sustainable_development_goals", "awards", "funders", "referenced_works_count",
    "abstract_inverted_index",
])


def get(path, **params):
    if KEY:
        params["api_key"] = KEY
    url = f"{API}/{path}?{urllib.parse.urlencode(params, safe=':,|')}"
    for attempt in range(6):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "leechsc-observatorio/0.1"})
            with urllib.request.urlopen(req, timeout=120) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 502, 503, 504) or attempt == 5:
                raise
            time.sleep(2 ** attempt * 3)
        except (urllib.error.URLError, OSError):  # inclui timeout e conexão derrubada
            if attempt == 5:
                raise
            time.sleep(2 ** attempt * 3)


def read_jsonl(p):
    with gzip.open(p, "rt", encoding="utf-8") as f:
        return [json.loads(line) for line in f]


def write_jsonl(p, rows):
    with gzip.open(p, "wt", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


short = lambda u: u.rsplit("/", 1)[-1] if u else None

# --- 1. trabalhos
# Sem chave, a API não pagina por cursor, e paginar com page= dá ordem instável (registros
# repetidos e pulados). Então: janelas de data com no máximo 200 trabalhos, uma página cada,
# partidas ao meio quando passam disso. Cada janela fica salva em raw/windows/ (retomável).
win_dir = RAW / "windows"
win_dir.mkdir(exist_ok=True)
total = get("works", filter=FILTER, per_page=1, select="id")["meta"]["count"]
by_year = {int(g["key"]): g["count"] for g in get("works", filter=FILTER, group_by="publication_year", per_page=200)["group_by"]}


def window(lo: date, hi: date):
    f = win_dir / f"{lo}_{hi}.json"
    if f.exists():
        return json.loads(f.read_text(encoding="utf-8"))
    d = get("works", filter=f"{FILTER},from_publication_date:{lo},to_publication_date:{hi}", select=SELECT, per_page=200)
    if d["meta"]["count"] > 200:
        assert lo < hi, (lo, d["meta"]["count"])  # mais de 200 num só dia: precisaria de outro corte
        mid = lo + (hi - lo) // 2
        return window(lo, mid) + window(mid + timedelta(days=1), hi)
    f.write_text(json.dumps(d["results"], ensure_ascii=False), encoding="utf-8")
    return d["results"]


ranges = [(date(1900, 1, 1), date(1999, 12, 31))]
for y in sorted(y for y in by_year if y >= 2000):
    n = -(-by_year[y] // 150)  # janelas iniciais de ~150, para raramente precisar partir
    start, days = date(y, 1, 1), (date(y, 12, 31) - date(y, 1, 1)).days + 1
    cuts = [start + timedelta(days=days * k // n) for k in range(n + 1)]
    ranges += [(cuts[k], cuts[k + 1] - timedelta(days=1)) for k in range(n)]
works = []
for lo, hi in ranges:
    works += window(lo, hi)
    print(f"\r{len(works):,} / {total:,}  ({lo} a {hi})   ", end="", flush=True)
print()
works = list({w["id"]: w for w in works}.values())
if len(works) != total:
    print(f"aviso: {len(works):,} trabalhos únicos de {total:,} contados pela API agora "
          "(a base muda dia a dia; janelas antigas no cache não veem trabalhos novos)")

# --- 2. autores truncados em 100 na listagem: registro completo, um por arquivo, em paralelo
full_dir = RAW / "full"
full_dir.mkdir(exist_ok=True)
full_path = lambda wid: full_dir / f"{wid}.json.gz"
todo = [short(w["id"]) for w in works if w.get("is_authors_truncated") and not full_path(short(w["id"])).exists()]


def fetch_full(wid):
    rec = get(f"works/{wid}", select=SELECT)
    tmp = full_path(wid).with_suffix(".tmp")
    with gzip.open(tmp, "wt", encoding="utf-8") as f:
        json.dump(rec, f, ensure_ascii=False)
    tmp.replace(full_path(wid))


with ThreadPoolExecutor(6) as pool:
    for k, _ in enumerate(pool.map(fetch_full, todo), 1):
        if k % 50 == 0 or k == len(todo):
            print(f"\rautores completos {k:,} / {len(todo):,}", end="", flush=True)
if todo:
    print()


def complete(w):
    if not w.get("is_authors_truncated"):
        return w
    with gzip.open(full_path(short(w["id"])), "rt", encoding="utf-8") as f:
        return json.load(f)


# --- 3. tabelas
def abstract(inv):
    if not inv:
        return None
    pos = {p: word for word, ps in inv.items() for p in ps}
    return " ".join(pos[i] for i in sorted(pos))


W, A, T, K, F, G, S, P = [], [], [], [], [], [], [], []
AUTH_SCHEMA = pa.schema([(c, t) for c, t in [
    ("work_id", pa.string()), ("posicao", pa.string()), ("author_id", pa.string()), ("autor", pa.string()),
    ("orcid", pa.string()), ("correspondente", pa.bool_()), ("paises_autor", pa.string()),
    ("afiliacao_original", pa.string()), ("institution_id", pa.string()), ("instituicao", pa.string()),
    ("pais_instituicao", pa.string()), ("tipo_instituicao", pa.string())]])
auth_writer = pq.ParquetWriter(OUT / "authorships.parquet", AUTH_SCHEMA, compression="zstd")
n_auth, inst_ids = 0, set()


def flush_authorships():
    global A, n_auth
    if A:
        auth_writer.write_table(pa.Table.from_pylist(A, schema=AUTH_SCHEMA))
        n_auth += len(A)
        A = []


for n, w in enumerate(works, 1):
    w = complete(w)
    wid = short(w["id"])
    loc = w.get("primary_location") or {}
    src = loc.get("source") or {}
    oa = w.get("open_access") or {}
    pt = w.get("primary_topic") or {}
    cnp = w.get("citation_normalized_percentile") or {}
    bib = w.get("biblio") or {}
    au = w["authorships"]
    countries = sorted({c for a in au for c in a.get("countries", [])})
    br_insts, cn_insts = set(), set()
    for a in au:
        for i in a["institutions"]:
            if i.get("country_code") == "BR":
                br_insts.add(short(i["id"]))
            elif i.get("country_code") == "CN":
                cn_insts.add(short(i["id"]))
    W.append({
        "work_id": wid,
        "doi": w.get("doi"),
        "titulo": w.get("title"),
        "ano": w.get("publication_year"),
        "data": w.get("publication_date"),
        "tipo": w.get("type"),
        "idioma": w.get("language"),
        "fonte": src.get("display_name"),
        "fonte_id": short(src.get("id")),
        "fonte_tipo": src.get("type"),
        "issn_l": src.get("issn_l"),
        "editora": src.get("host_organization_name"),
        "volume": bib.get("volume"),
        "paginas": "-".join(x for x in (bib.get("first_page"), bib.get("last_page")) if x) or None,
        "acesso_aberto": oa.get("is_oa"),
        "oa_status": oa.get("oa_status"),
        "citacoes": w.get("cited_by_count"),
        "fwci": w.get("fwci"),
        "percentil_citacoes": cnp.get("value"),
        "top_10pct": cnp.get("is_in_top_10_percent"),
        "top_1pct": cnp.get("is_in_top_1_percent"),
        "n_referencias": w.get("referenced_works_count"),
        "topico": pt.get("display_name"),
        "subarea": (pt.get("subfield") or {}).get("display_name"),
        "area": (pt.get("field") or {}).get("display_name"),
        "dominio": (pt.get("domain") or {}).get("display_name"),
        "n_autores": len(au),
        "n_autores_br": sum("BR" in a.get("countries", []) for a in au),
        "n_autores_cn": sum("CN" in a.get("countries", []) for a in au),
        "n_paises": len(countries),
        "paises": ";".join(countries),
        "so_br_cn": set(countries) <= {"BR", "CN"},
        "n_instituicoes": w.get("institutions_distinct_count"),
        "autor_corresp_paises": ";".join(sorted({c for a in au if a.get("is_corresponding") for c in a.get("countries", [])})),
        "retratado": w.get("is_retracted"),
        "resumo": abstract(w.get("abstract_inverted_index")),
    })
    for a in au:
        base = {
            "work_id": wid,
            "posicao": a.get("author_position"),
            "author_id": short((a.get("author") or {}).get("id")),
            "autor": (a.get("author") or {}).get("display_name"),
            "orcid": (a.get("author") or {}).get("orcid"),
            "correspondente": a.get("is_corresponding"),
            "paises_autor": ";".join(a.get("countries", [])),
            "afiliacao_original": " | ".join(a.get("raw_affiliation_strings") or []) or None,
        }
        for i in a["institutions"] or [{}]:
            if i.get("id"):
                inst_ids.add(short(i["id"]))
            A.append({**base, "institution_id": short(i.get("id")), "instituicao": i.get("display_name"),
                      "pais_instituicao": i.get("country_code"), "tipo_instituicao": i.get("type")})
    for t in w.get("topics") or []:
        T.append({"work_id": wid, "topico": t["display_name"], "topico_id": short(t["id"]), "escore": t.get("score"),
                  "subarea": (t.get("subfield") or {}).get("display_name"),
                  "area": (t.get("field") or {}).get("display_name"),
                  "dominio": (t.get("domain") or {}).get("display_name")})
    for k in w.get("keywords") or []:
        K.append({"work_id": wid, "palavra_chave": k["display_name"], "escore": k.get("score")})
    for f in w.get("funders") or []:
        F.append({"work_id": wid, "funder_id": short(f["id"]), "financiador": f["display_name"], "ror": f.get("ror")})
    for g in w.get("awards") or []:
        G.append({"work_id": wid, "funder_id": short(g.get("funder_id")), "financiador": g.get("funder_display_name"),
                  "codigo": g.get("funder_award_id"), "award_id": short(g.get("id"))})
    for s in w.get("sustainable_development_goals") or []:
        S.append({"work_id": wid, "ods": s["display_name"], "ods_id": short(s["id"]), "escore": s.get("score")})
    peso = 1 / (len(br_insts) * len(cn_insts)) if br_insts and cn_insts else None
    for b in br_insts:
        for c in cn_insts:
            P.append({"work_id": wid, "ano": w.get("publication_year"), "inst_br": b, "inst_cn": c, "peso": peso})
    if len(A) > 200_000:
        flush_authorships()
    if n % 1000 == 0:
        print(f"\rtabelas {n:,} / {len(works):,}", end="", flush=True)
flush_authorships()
auth_writer.close()
print()

# --- 4. instituições (geo: cidade, estado/província), 100 por requisição
inst_raw = RAW / "institutions.jsonl.gz"
insts = read_jsonl(inst_raw) if inst_raw.exists() else []
have = {short(i["id"]) for i in insts}
todo = sorted(inst_ids - have)
for k in range(0, len(todo), 100):
    d = get("institutions", filter="openalex:" + "|".join(todo[k:k + 100]), per_page=100,
            select="id,display_name,ror,country_code,type,geo,lineage,works_count,cited_by_count")
    insts += d["results"]
    print(f"\rinstituições {min(k + 100, len(todo)):,} / {len(todo):,}", end="", flush=True)
if todo:
    print()
    write_jsonl(inst_raw, insts)

I = pd.DataFrame([{
    "institution_id": short(i["id"]),
    "instituicao": i["display_name"],
    "ror": i.get("ror"),
    "pais": i.get("country_code"),
    "tipo": i.get("type"),
    "cidade": (i.get("geo") or {}).get("city"),
    "regiao": (i.get("geo") or {}).get("region"),  # estado (BR) / província (CN), quando informado
    "lat": (i.get("geo") or {}).get("latitude"),
    "lon": (i.get("geo") or {}).get("longitude"),
    "mae_id": short(i["lineage"][0]) if i.get("lineage") and i["lineage"][0] != i["id"] else None,
    "trabalhos_total": i.get("works_count"),
    "citacoes_total": i.get("cited_by_count"),
} for i in insts])
names = I.set_index("institution_id")
pairs = pd.DataFrame(P)
if len(pairs):
    for side in ("br", "cn"):
        pairs[f"nome_{side}"] = pairs[f"inst_{side}"].map(names.instituicao)
        pairs[f"regiao_{side}"] = pairs[f"inst_{side}"].map(names.regiao)

tables = {"works": pd.DataFrame(W), "institutions": I, "topics": pd.DataFrame(T),
          "keywords": pd.DataFrame(K), "funders": pd.DataFrame(F), "awards": pd.DataFrame(G),
          "sdgs": pd.DataFrame(S), "inst_pairs": pairs}
for name, df in tables.items():
    df.to_parquet(OUT / f"{name}.parquet", index=False, compression="zstd")
    print(f"{name:13} {len(df):>9,} linhas")
print(f"{'authorships':13} {n_auth:>9,} linhas")
