"""Cobertura integral das 497 sedes municipais; zonas editoriais, não limites oficiais."""
import json
import math
from collections import defaultdict
from datetime import timedelta
from pathlib import Path
from .. import config, estado
from .cobertura_rs import valor, risco

def cadastro():
    core = config.locations_by_tier(3)
    extras = json.loads((config.ROOT / "data/locais_rs_varredura.json").read_text())["locations"]
    official = json.loads((config.ROOT / "data/municipios_rs.json").read_text())["municipios"]
    all_places = list(core)
    for p in extras:
        # Associação editorial pela sede mais próxima, não região administrativa.
        def dist(q):
            lat = math.radians((p["latitude"] + q["latitude"])/2)
            return (p["latitude"]-q["latitude"])**2 + ((p["longitude"]-q["longitude"])*math.cos(lat))**2
        near = min(core, key=dist)
        all_places.append(dict(p, zone=near["zone"], municipality=p["id"], sample_tier=2,
                               spatial_fit="alto", type="city"))
    codes = [str(p["ibge"]) for p in all_places]
    if len(codes) != 497 or len(set(codes)) != 497 or set(codes) != set(official):
        raise ValueError("Cadastro estadual incompleto ou duplicado")
    return all_places

def valido(raw, dia):
    return all(valor(raw, f, dia) is not None for f in
               ("temperature_2m_min", "temperature_2m_max", "precipitation_sum")) and valor(raw,"precipitation_sum",dia)>=0

def relatorio(places, points, dia):
    grupos = defaultdict(list)
    municipios = []
    for p in places:
        raw = points.get(p["id"], {})
        row = dict(id=p["id"], ibge=p["ibge"], nome=p["name"], zone=p["zone"],
                   minima=valor(raw,"temperature_2m_min",dia), maxima=valor(raw,"temperature_2m_max",dia),
                   chuva_mm=valor(raw,"precipitation_sum",dia), vento_kmh=valor(raw,"wind_speed_10m_max",dia),
                   valido=valido(raw,dia))
        municipios.append(row)
        grupos[p["zone"]].append(row)
    regioes = []
    for rotulo, _, zonas in estado.regioes():
        rows = [r for z in zonas for r in grupos[z]]
        good = [r for r in rows if r["valido"]]
        regioes.append(dict(regiao=rotulo, zonas=zonas, total=len(rows), validos=len(good),
                            minima=min((r["minima"] for r in good),default=None),
                            maxima=max((r["maxima"] for r in good),default=None),
                            chuva_max=max((r["chuva_mm"] for r in good),default=None)))
    return dict(data=dia,total=len(places),validos=sum(r["valido"] for r in municipios),
                faltantes=[r["nome"] for r in municipios if not r["valido"]],
                regioes=regioes,municipios=municipios)

def representantes(places,points,dia,ordinal):
    """Um município por cada uma das 12 zonas, todos elegíveis ao rodízio."""
    out=[]
    for i,(rotulo,_,zonas) in enumerate(estado.regioes()):
        opts=sorted((p for p in places if p["zone"] in zonas and valido(points.get(p["id"],{}),dia)),key=lambda p:p["id"])
        if not opts:
            raise ValueError("Sem previsão válida para "+rotulo)
        base=opts[(ordinal+i)%len(opts)]
        out.append(max([base]+opts,key=lambda p:risco(points[p["id"]],dia)))
    if len(out)!=12:
        raise ValueError("São exigidas as 12 regiões editoriais")
    return out

def salvar(report,path):
    path=Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
