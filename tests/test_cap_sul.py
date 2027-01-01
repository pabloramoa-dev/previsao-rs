import datetime as dt
import json
import xml.etree.ElementTree as ET
from cap_sul import cadastro, ler, raiz, urgente, assinatura, consultar, INMET, IDAP
NOW=dt.datetime.fromisoformat("2027-01-01T10:00:00-03:00")
UF="RS" if len(cadastro())==497 else "SC"
COD=next(iter(cadastro()))
NAME,LAT,LON=cadastro()[COD]
NS="urn:oasis:names:tc:emergency:cap:1.2"
def cap(ident="x",severity="Severe",area=None,msg="Alert",refs="",event="Tornado",status="Actual",start="2027-01-01T10:00:00-03:00",end="2027-01-01T12:00:00-03:00"):
    area=area or f"<geocode><valueName>IBGE</valueName><value>{COD}, 9999999</value></geocode>"
    return f'<alert xmlns="{NS}"><identifier>{ident}</identifier><sender>avisos@inmet.gov.br</sender><sent>2027-01-01T09:45:00-03:00</sent><status>{status}</status><scope>Public</scope><msgType>{msg}</msgType><references>{refs}</references><info><language>pt-BR</language><event>{event}</event><severity>{severity}</severity><onset>{start}</onset><expires>{end}</expires><area>{area}</area></info></alert>'
def parse(*xs):
    return ler(raiz(("<rss>"+"".join(xs)+"</rss>").encode()),NOW,cadastro(),UF,"INMET")
def test_cadastro():assert len(cadastro()) in (295,497)
def test_geocodes():
    a=parse(cap())[0];assert COD in a["codigos"] and urgente(a,NOW)
def test_poligono():
    p=f"{LAT-.02},{LON-.02} {LAT-.02},{LON+.02} {LAT+.02},{LON+.02} {LAT+.02},{LON-.02}"
    assert COD in parse(cap(area=f"<polygon>{p}</polygon>"))[0]["codigos"]
def test_nome_uf():assert COD in parse(cap(area=f"<areaDesc>{NAME} - {UF}</areaDesc>"))[0]["codigos"]
def test_outro_estado():assert not parse(cap(area="<geocode><value>9999999</value></geocode>"))
def test_cancelamento():
    assert not parse(cap(),cap(ident="c",msg="Cancel",refs="avisos@inmet.gov.br,x,2027-01-01T09:45:00-03:00"))
def test_update():
    a=parse(cap(),cap(ident="u",severity="Extreme",msg="Update",refs="avisos@inmet.gov.br,x,2027-01-01T09:45:00-03:00"))
    assert len(a)==1 and a[0]["id"]=="x" and a[0]["severidade"]=="Extreme"
def test_amarelo():assert not urgente(parse(cap(severity="Moderate"))[0],NOW)
def test_laranja_longo():assert not urgente(parse(cap(event="Tempestade",end="2027-01-01T23:00:00-03:00"))[0],NOW)
def test_expirado():assert not parse(cap(end="2027-01-01T09:00:00-03:00"))
def test_futuro():assert not urgente(parse(cap(start="2027-01-01T17:00:00-03:00",end="2027-01-01T19:00:00-03:00"))[0],NOW)
def test_identidade_semantica():
    assert assinatura(parse(cap())[0])==assinatura(parse(cap(ident="y"))[0])
def test_inmet_sem_cidades_lista():
    def fetch(url):
        if url==INMET:return json.dumps({"hoje":[{"id":123}],"futuro":[]}).encode()
        return cap().encode()
    a,e=consultar(NOW,cadastro(),UF,"INMET",fetch)
    assert a and not e and a[0]["lista_id"]=="123"
def test_link_idap():
    def fetch(url):
        if url==IDAP:return b'<rss><channel><item><link>https://idapfile.mdr.gov.br/test.xml</link></item></channel></rss>'
        return cap().encode()
    a,e=consultar(NOW,cadastro(),UF,"Defesa Civil (IDAP)",fetch)
    assert a and not e
