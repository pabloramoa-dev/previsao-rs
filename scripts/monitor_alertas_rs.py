"""Consulta os avisos do INMET válidos no RS; produz relatório, nunca publica."""
import json, os
from datetime import datetime, timedelta
import re
import xml.etree.ElementTree as ET
from urllib.parse import urlparse
from pathlib import Path
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo
from scripts.defesa_civil_portal_rs import consultar_portal
import cap_sul
TZ=ZoneInfo("America/Sao_Paulo")
URL="https://apiprevmet3.inmet.gov.br/avisos/ativos"
IDAP="https://idapfile.mdr.gov.br/idap/api/rss/cap"
PORTAL="https://defesacivil.rs.gov.br/avisos-e-boletins"
NS="{urn:oasis:names:tc:emergency:cap:1.2}"
# Tudo o que o INMET emite e afeta o RS: temporal, granizo, chuva volumosa,
# alagamento/inundação, vento (incl. tornado e ciclone), frio, calor e mar.
PALAVRAS=("tempestade","temporal","chuva","acumulado","granizo","inunda","alaga","enchente","deslizamento",
          "vendaval","vento","enxurrada","tornado","ciclone","ressaca","geada","onda de frio","declínio de temperatura",
          "declinio de temperatura","onda de calor","baixa umidade","neve")
def lista(v):
    if isinstance(v,list):return [str(s).strip() for s in v]
    return [s.strip() for s in str(v or "").split(",") if s.strip()]
def instante(data,hora):
    if not data or not hora:return None
    try:return datetime.fromisoformat(str(data)[:10]+"T"+str(hora)[:5]).replace(tzinfo=TZ)
    except ValueError:return None
def normalizar(payload,agora=None):
    if not isinstance(payload,dict) or not isinstance(payload.get("hoje"),list) or not isinstance(payload.get("futuro"),list):
        raise ValueError("Esquema do INMET mudou; publicação bloqueada")
    agora=agora or datetime.now(TZ)
    por_id={}
    for a in payload["hoje"]+payload["futuro"]:
        if not isinstance(a,dict):continue
        id_=str(a.get("id_aviso") or a.get("id") or "")
        if id_ and (id_ not in por_id or int(a.get("id_sequencia") or 0)>int(por_id[id_].get("id_sequencia") or 0)):
            por_id[id_]=a
    out=[]
    for id_,a in por_id.items():
        if a.get("encerrado"):continue
        ibges=sorted({c for c in lista(a.get("geocodes")) if re.fullmatch(r"43\d{5}",c)})
        if not ibges:continue
        ini,fim=instante(a.get("data_inicio"),a.get("hora_inicio")),instante(a.get("data_fim"),a.get("hora_fim"))
        if not ini or not fim or not agora<fim or ini>agora+timedelta(hours=24) or ini>=fim:continue
        tipo=str(a.get("descricao") or "")
        if not any(s in tipo.lower() for s in PALAVRAS):continue
        out.append({"id_aviso":id_,"id_sequencia":int(a.get("id_sequencia") or 0),"tipo":tipo,"severidade":a.get("severidade"),
                    "inicio":ini.isoformat(),"fim":fim.isoformat(),
                    "municipios_rs":len(ibges),"geocodes_rs":ibges,"municipios_texto":str(a.get("municipios") or ""),
                    "riscos":a.get("riscos"),"instrucoes":a.get("instrucoes"),"fonte":URL,"orgao":"INMET"})
    return out
def evento_meteorologico(a):
    return any(cap_sul.norm(k) in cap_sul.norm(a["evento"]) for k in PALAVRAS)

def converter_cap(a):
    orgao="INMET" if a["fonte"]=="INMET" else "Defesa Civil"
    return dict(id_aviso=str(a.get("lista_id") or a["id"]) if orgao=="INMET" else "idap:"+a["id"],
        tipo=a["evento"],severidade={"Minor":"Perigo potencial","Moderate":"Perigo potencial","Severe":"Perigo","Extreme":"Grande perigo"}[a["severidade"]],
        inicio=a["inicio"],fim=a["fim"],emitido_em=a["emitido_em"],municipios_rs=len(a["codigos"]),geocodes_rs=a["codigos"],
        cidades=a["cidades"],municipios_texto="",riscos=a["descricao"],instrucoes=a["instrucoes"],
        fonte=a["url"],orgao=orgao,cap_urgente=cap_sul.urgente(a,datetime.now(TZ)),assinatura=cap_sul.assinatura(a))

def normalizar_cap(raw, agora):
    return [converter_cap(a) for a in cap_sul.ler(cap_sul.raiz(raw),agora,cap_sul.cadastro(),"RS","Defesa Civil (IDAP)") if evento_meteorologico(a)]

def consultar_defesa_civil(agora):
    resultado={"portal":PORTAL,"feed":IDAP,"status":"indisponivel","avisos":[]}
    try:
        aa, erros=cap_sul.consultar(agora,cap_sul.cadastro(),"RS","Defesa Civil (IDAP)")
        resultado.update(status="parcial" if erros else "ok",avisos=[converter_cap(a) for a in aa if evento_meteorologico(a)],pendencias=erros)
        if erros:
            for a in resultado["avisos"]:a["cap_urgente"]=False
    except Exception as e:
        resultado["erro"]=type(e).__name__
    if os.getenv("RS_ALERTA_URGENTE")=="true":return resultado
    try:
        req=Request(PORTAL,headers={"User-Agent":"previsaors/1.0"})
        with urlopen(req,timeout=25) as response:
            body=response.read(2_000_000).decode("utf-8",errors="replace")
        from html.parser import HTMLParser
        from urllib.parse import urljoin
        class Links(HTMLParser):
            def __init__(self): super().__init__(); self.links=[]
            def handle_starttag(self,tag,attrs):
                href=dict(attrs).get("href","")
                if tag=="a" and "aviso" in href.casefold() and ".pdf" in href.casefold():
                    u=urljoin(PORTAL,href)
                    if urlparse(u).hostname in ("defesacivil.rs.gov.br","www.defesacivil.rs.gov.br","admin.defesacivil.rs.gov.br"):
                        self.links.append(u)
        parser=Links();parser.feed(body)
        resultado["boletins_para_revisao"]=list(dict.fromkeys(parser.links))[:8]
        resultado["portal_status"]="ok"
    except Exception as e: resultado["portal_status"]="indisponivel"
    return resultado

def main():
    req=Request(URL,headers={"User-Agent":"previsaors/1.0 (github.com/pabloramoa-dev/previsao-rs)"})
    now=datetime.now(TZ)
    inmet_status="ok"
    rapido=os.getenv("RS_ALERTA_URGENTE")=="true"
    try:
        aa,erros=cap_sul.consultar(now,cap_sul.cadastro(),"RS","INMET")
        avisos=[converter_cap(a) for a in aa if evento_meteorologico(a)]
        if erros:
            inmet_status="parcial"
            print("INMET revisão:",erros)
            for a in avisos:a["cap_urgente"]=False
    except Exception as e:
        inmet_status="indisponivel:"+type(e).__name__
        avisos=[]
        if not rapido:
            try:
                with urlopen(req,timeout=35) as r:avisos=normalizar(json.load(r),now)
                inmet_status="lista_sem_cap"
            except Exception:pass
    defesa=consultar_defesa_civil(now)
    portal_avisos, portal_status=consultar_portal(now)
    sedes=cap_sul.cadastro()
    for a in portal_avisos:
        a["cidades"]=[sedes[c][0] for c in a["geocodes_rs"] if c in sedes]
        a["assinatura"]=cap_sul.assinatura(a)
        a["cap_urgente"]=cap_sul.urgente(dict(a,evento=a["tipo"],severidade={"Perigo":"Severe","Grande perigo":"Extreme"}.get(a["severidade"],""),emitido_em=a["inicio"]),now)
    defesa["avisos_portal"]=portal_avisos
    defesa["alertas_html_status"]=portal_status
    avisos+=defesa["avisos"]+portal_avisos
    # Se CAP e portal descrevem o mesmo risco/município, preferir o CAP
    # (identificador oficial), sem publicar o mesmo alerta duas vezes.
    cap=defesa["avisos"]
    def duplicado(a):
        if a not in portal_avisos: return False
        return any(set(a["geocodes_rs"])==set(b["geocodes_rs"]) and a["severidade"]==b["severidade"]
                   and (a["tipo"].lower().split()[0] in b["tipo"].lower() or b["tipo"].lower().split()[0] in a["tipo"].lower())
                   and abs((datetime.fromisoformat(a["fim"])-datetime.fromisoformat(b["fim"])).total_seconds())<3600
                   for b in cap)
    avisos=[a for a in avisos if not duplicado(a)]
    print(f"INMET={inmet_status}; Defesa Civil HTML={portal_status}; alertas HTML={len(portal_avisos)}")
    # Conferência de todos os códigos oficiais, inclusive cidades fora do rodízio.
    cadastro=json.loads((Path(__file__).resolve().parents[1]/"data/municipios_rs.json").read_text())["municipios"]
    if len(cadastro)!=497: raise ValueError("Cadastro IBGE RS incompleto")
    for a in avisos:
        a["geocodes_rs"]=sorted(set(a["geocodes_rs"]) & set(cadastro))
        a["municipios_rs"]=len(a["geocodes_rs"])
    avisos=[a for a in avisos if a["municipios_rs"]]
    por_tipo={}
    for a in avisos: por_tipo.setdefault(a["tipo"],set()).update(a["geocodes_rs"])
    cobertura={"total_municipios":497,"municipios_com_aviso_identificado":len(set().union(*por_tipo.values())) if por_tipo else 0,
               "por_tipo":{k:{"municipios":len(v),"percentual":round(100*len(v)/497,1),"codigos":sorted(v)} for k,v in por_tipo.items()},
               "fontes":{"inmet":inmet_status,"idap":defesa["status"],"portal":portal_status},
               "limites":"Fontes oficiais consultadas; boletins PDF, polígonos sem códigos e avisos municipais fora dos feeds podem exigir revisão."}
    # SACE: registrar disponibilidade do portal e bacias a revisar.
    # Não afirmar que cotas foram medidas/validadas.
    riscos_path=Path(__file__).resolve().parents[1]/"config/riscos_rs.json"
    riscos=json.loads(riscos_path.read_text(encoding="utf-8"))
    hidro={"fonte":riscos["portal_hidrologia"],"bacias":riscos["bacias"],"status":"revisao_humana_necessaria","cotas_verificadas":False}
    try:
        if rapido:raise ValueError("plantão CAP")
        with urlopen(Request(hidro["fonte"],headers={"User-Agent":"previsaors/2.0"}),timeout=20) as response:
            hidro["portal_http"]=response.status
    except Exception as e:
        hidro["status"]="indisponivel"
        hidro["erro"]=type(e).__name__
    out=Path("output/alertas_rs.json");out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps({"consultado_em":now.isoformat(),"avisos":avisos,"autopublicacao":"ver alerta_auto_rs","defesa_civil":defesa,"verificacao_hidrologica":False,"hidrologia":hidro,"cobertura_estadual":cobertura},ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    lines=[f"## Monitoramento de alertas RS — {now:%d/%m/%Y %H:%M}","",f"- Fonte: [INMET]({URL})",f"- Avisos oficiais vigentes ou iniciando em até 24h no RS: **{len(avisos)}**",f"- Defesa Civil (IDAP): {defesa['status']}; portal: {defesa.get('portal_status')}; avisos CAP com IBGE RS: {len(defesa['avisos'])}",f"- Boletins estaduais para revisão: {PORTAL}","- Publicação: decidida por scripts/alerta_auto_rs.py (só aviso oficial inédito)",""]
    lines += [f"- {a['tipo']} — {a['severidade']} — {a['municipios_rs']} municípios — até {a['fim']}" for a in avisos]
    if defesa["status"]!="ok": lines.append("ATENÇÃO: fonte IDAP indisponível; ausência de alertas não confirmada.")
    lines.append(f"- Hidrologia: {hidro['status']} — {hidro['fonte']} — cotas não validadas automaticamente.")
    if not avisos:lines.append("Nenhum aviso elegível nas fontes consultadas; não é garantia de ausência de perigo. Boletins estaduais não estruturados exigem revisão.")
    txt="\n".join(lines)+"\n"
    print(txt)
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"],"a",encoding="utf-8") as f:f.write(txt)
if __name__=="__main__":main()
