"""CAP oficial: geometria das sedes IBGE, atualização/cancelamento e urgência.
Não confunde risco previsto com ocorrência confirmada. Sem área verificável, não publica.
"""
import datetime as dt
import json
import re
import unicodedata
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urljoin, urlparse
import requests

INMET = "https://apiprevmet3.inmet.gov.br/avisos/ativos"
IDAP = "https://idapfile.mdr.gov.br/idap/api/rss/cap"
HOSTS = {"apiprevmet3.inmet.gov.br", "idapfile.mdr.gov.br", "idap.mdr.gov.br", "idapfile.midr.gov.br"}
SEVERIDADES = {"Minor":1, "Moderate":1, "Severe":2, "Extreme":3}

def norm(s):
    return "".join(c for c in unicodedata.normalize("NFD",str(s)) if not unicodedata.combining(c)).casefold()

def campo(el, key):
    return (el.findtext("{*}"+key) or "").strip()

def cadastro():
    d=json.loads((Path(__file__).resolve().parent/"data/sedes_cap.json").read_text(encoding="utf-8"))
    if len(d) not in (295,497): raise ValueError("Cadastro de sedes incompleto")
    return d

def baixar(url):
    if urlparse(url).scheme!="https" or urlparse(url).hostname not in HOSTS:
        raise ValueError("Fonte CAP não autorizada")
    r=requests.get(url,timeout=(8,18),headers={"User-Agent":"PrevisaoSul/2.0"},allow_redirects=False)
    r.raise_for_status()
    if r.status_code!=200 or len(r.content)>30_000_000: raise ValueError("Resposta CAP inválida")
    return r.content

def dentro(lat,lon,pts):
    dentro=False
    for (y1,x1),(y2,x2) in zip(pts,pts[1:]+pts[:1]):
        cruz=(lon-x1)*(y2-y1)-(lat-y1)*(x2-x1)
        if abs(cruz)<1e-9 and min(x1,x2)-1e-9<=lon<=max(x1,x2)+1e-9 and min(y1,y2)-1e-9<=lat<=max(y1,y2)+1e-9: return True
        if (y1>lat)!=(y2>lat) and lon<(x2-x1)*(lat-y1)/(y2-y1)+x1: dentro=not dentro
    return dentro

def areas(info, cidades, uf):
    codes=set()
    nomes={norm(v[0]):k for k,v in cidades.items()}
    for area in info.findall("{*}area"):
        for geo in area.findall("{*}geocode"):
            for cod in re.findall(r"\b\d{7}\b",campo(geo,"value")):
                if cod in cidades: codes.add(cod)
        for poli in area.findall("{*}polygon"):
            try:
                pts=[tuple(map(float,p.split(","))) for p in (poli.text or "").split()]
                if 3<=len(pts)<=20000 and all(len(p)==2 and -90<=p[0]<=90 and -180<=p[1]<=180 for p in pts):
                    miny,maxy=min(p[0] for p in pts),max(p[0] for p in pts)
                    minx,maxx=min(p[1] for p in pts),max(p[1] for p in pts)
                    codes.update(c for c,(_,y,x) in cidades.items() if miny<=y<=maxy and minx<=x<=maxx and dentro(y,x,pts))
            except (ValueError,TypeError): pass
        for item in re.split(r"[,;]",campo(area,"areaDesc")):
            m=re.fullmatch(r"\s*(.*?)\s*[-/]\s*"+uf+r"\s*",item,re.I)
            if m and norm(m[1]) in nomes: codes.add(nomes[norm(m[1])])
    for p in info.findall("{*}parameter"):
        if norm(campo(p,"valueName")) in ("municipios","municipalities","geocodes"):
            codes.update(c for c in re.findall(r"\b\d{7}\b",campo(p,"value")) if c in cidades)
    return sorted(codes)

def raiz(raw):
    root=ET.fromstring(raw)
    return [root] if root.tag.split("}")[-1]=="alert" else list(root.findall(".//{*}alert"))

def ler(alertas, agora, cidades, uf, fonte, pendencias=None):
    cancelados=set()
    for a in alertas:
        if campo(a,"status")=="Actual" and campo(a,"scope")=="Public" and campo(a,"msgType") in ("Cancel","Update"):
            for ref in campo(a,"references").split():
                partes=ref.split(",")
                if len(partes)>=2: cancelados.add((partes[0],partes[1]))
    out={}
    for a in alertas:
        ident,sender=campo(a,"identifier"),campo(a,"sender")
        if not ident or not sender or (sender,ident) in cancelados or campo(a,"status")!="Actual" or campo(a,"scope")!="Public" or campo(a,"msgType") not in ("Alert","Update"): continue
        if fonte=="INMET" and not sender.casefold().endswith("@inmet.gov.br"): continue
        try:
            sent=dt.datetime.fromisoformat(campo(a,"sent"))
            if not sent.tzinfo or sent>agora+dt.timedelta(minutes=5):continue
        except ValueError:continue
        for info in a.findall("{*}info"):
            if campo(info,"language") and not campo(info,"language").casefold().startswith("pt"):continue
            try:
                ini=dt.datetime.fromisoformat(campo(info,"onset") or campo(info,"effective") or campo(a,"sent"))
                fim=dt.datetime.fromisoformat(campo(info,"expires"))
                if not ini.tzinfo or not fim.tzinfo or fim<=agora or ini>=fim or ini>agora+dt.timedelta(hours=24):continue
            except ValueError: continue
            sev=campo(info,"severity"); evento=campo(info,"event")
            if sev not in SEVERIDADES or not evento: continue
            codes=areas(info,cidades,uf)
            if not codes:
                desc=" ".join(campo(x,"areaDesc") for x in info.findall("{*}area"))
                reg="rio grande do sul" if uf=="RS" else "santa catarina"
                if pendencias is not None and (reg in norm(desc+" "+campo(info,"senderName")) or re.search(r"[-/]\s*"+uf+r"\b",desc,re.I)):
                    pendencias.append(f"{ident}: {evento} — área não resolvida")
                continue
            # Preservar o identificador raiz em atualizações; só escalada pode repetir.
            refs=[r.split(",") for r in campo(a,"references").split()]
            origem=next((r[1] for r in refs if len(r)>=2 and r[0]==sender),ident)
            key=(origem,evento,sev)
            item=dict(id=origem,lista_id=a.get("lista_id"),identificador=ident,evento=evento,severidade=sev,inicio=ini.isoformat(),fim=fim.isoformat(),
                emitido_em=sent.isoformat(),codigos=codes,cidades=[cidades[c][0] for c in codes],fonte=fonte,
                descricao=campo(info,"description"),instrucoes=campo(info,"instruction"),url=campo(info,"web") or (INMET if fonte=="INMET" else IDAP))
            if key in out:
                item["codigos"]=sorted(set(item["codigos"])|set(out[key]["codigos"]))
                item["cidades"]=[cidades[c][0] for c in item["codigos"]]
            out[key]=item
    return list(out.values())

def consultar(agora, cidades, uf, fonte, fetch=baixar):
    erros=[]; alerts=[]; links=[]
    if fonte=="INMET":
        j=json.loads(fetch(INMET))
        if not isinstance(j.get("hoje"),list) or not isinstance(j.get("futuro"),list):raise ValueError("Lista INMET inválida")
        ids={str(x.get("id") or x.get("id_aviso")) for x in j["hoje"]+j["futuro"]}
        links=["https://apiprevmet3.inmet.gov.br/avisos/rss/"+i for i in sorted(ids) if i.isdigit()]
        if len(ids)!=len(links):erros.append("ID INMET inválido")
    else:
        root=ET.fromstring(fetch(IDAP)); alerts=raiz(ET.tostring(root))
        for item in root.findall(".//{*}item")+root.findall(".//{*}entry"):
            if item.findall(".//{*}alert"):continue
            for n in item:
                if n.tag.split("}")[-1] not in ("link","enclosure"):continue
                u=urljoin(IDAP,n.get("href") or n.get("url") or n.text or "")
                if u!=IDAP and urlparse(u).scheme=="https" and urlparse(u).hostname in HOSTS-{"apiprevmet3.inmet.gov.br"}:links.append(u)
        if not alerts and not links and (root.tag.split("}")[-1] not in ("rss","feed") or root.findall(".//{*}item") or root.findall(".//{*}entry")):raise ValueError("Feed IDAP sem CAP reconhecido")
    def um(url):
        try:
            a=raiz(fetch(url))
            if not a:raise ValueError("Sem CAP")
            if fonte=="INMET":
                for el in a:el.set("lista_id",url.rsplit("/",1)[-1])
            return a,None
        except Exception as e:return [],str(e)[:150]
    links=list(dict.fromkeys(links))
    if len(links)>200:erros.append("Limite de 200 documentos atingido")
    with ThreadPoolExecutor(max_workers=8) as pool:
        for aa,err in pool.map(um,links[:200]):
            alerts.extend(aa)
            if err:erros.append(err)
    if links and not alerts:raise ValueError("CAP indisponível: "+str(erros[:1]))
    pend=[]
    out=ler(alerts,agora,cidades,uf,fonte,pend)
    # Se parte do feed falhou, uma revogação pode ter ficado inacessível.
    # Plantão urgente não deve publicar baseado em fonte incompleta.
    return out,erros+pend

def urgente(a, agora):
    try:
        ini=dt.datetime.fromisoformat(a["inicio"]); fim=dt.datetime.fromisoformat(a["fim"])
        sent=dt.datetime.fromisoformat(a["emitido_em"])
        sev=SEVERIDADES.get(a["severidade"],0)
        t=norm(a.get("evento") or a.get("tipo",""))
        return (ini<=agora+dt.timedelta(hours=2) and agora<fim and ini<fim and sent<=agora+dt.timedelta(minutes=5)
                and any(x in t for x in ("tornado","tempest","temporal","granizo","vendaval","vento","chuva","inund","enxurr","alag","ciclone"))
                and (sev==3 or (sev==2 and agora-sent<=dt.timedelta(hours=6) and ("tornado" in t or fim-ini<=dt.timedelta(hours=6)))))
    except (ValueError,TypeError,KeyError):return False

def assinatura(a):
    """Chave semântica adicional (mesma ameaça/área/validade entre fontes)."""
    import hashlib
    t=norm(a.get("evento") or a.get("tipo",""))
    tipo=next((k for k in ("tornado","granizo","tempest","temporal","chuva","inund","enxurr","alag","vento","vendaval","ciclone") if k in t),t)
    tipo={"tempest":"temporal","vendaval":"vento"}.get(tipo,tipo)
    cidades=sorted(norm(x) for x in (a.get("cidades") or a.get("geocodes_rs") or []))
    try: fim=dt.datetime.fromisoformat(a["fim"]).astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H")
    except (ValueError,KeyError): fim=str(a.get("fim"))
    return hashlib.sha256(json.dumps([tipo,cidades,fim],ensure_ascii=False).encode()).hexdigest()[:24]
