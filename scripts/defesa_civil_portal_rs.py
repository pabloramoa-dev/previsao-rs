"""Alertas explícitos do portal oficial da Defesa Civil RS, independentes do INMET.

Somente artigos com risco, validade e municípios identificáveis. Boletins sem
classificação/validade inequívocas continuam sinalizados para revisão.
"""
import json
import re
import unicodedata
from datetime import datetime, timedelta
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo
from concurrent.futures import ThreadPoolExecutor

TZ = ZoneInfo("America/Sao_Paulo")
HOME = "https://defesacivil.rs.gov.br/inicial"
HOSTS = {"defesacivil.rs.gov.br", "www.defesacivil.rs.gov.br", "www3.defesacivil.rs.gov.br"}
# Fonte oficial verificada para a edição extraordinária de 29/11; a validade
# da própria página sempre é revalidada. Não é um aviso sintético.
EXTRA = "https://www.defesacivil.rs.gov.br/defesa-civil-alerta-inundacao-no-rio-uruguai-risco-muito-alto-de-inundacao-em-itaqui-6b0cb37d60130"
MONTHS = {m: i for i, m in enumerate("janeiro fevereiro marco abril maio junho julho agosto setembro outubro novembro dezembro".split(), 1)}
HAZARDS = (("inunda", "Inundação"), ("transbord", "Transbordamento"), ("alagamento", "Alagamento"),
           ("enchente", "Enchente"), ("tornado", "Tornado"), ("granizo", "Granizo"),
           ("tempestade", "Tempestade"), ("temporal", "Temporal"), ("vendaval", "Vendaval"),
           ("ciclone", "Ciclone"), ("chuva", "Chuva intensa"), ("deslizamento", "Deslizamento"),
           ("vento", "Ventos fortes"))

def fold(s):
    return "".join(c for c in unicodedata.normalize("NFKD", s.casefold()) if not unicodedata.combining(c))

def allowed(url):
    p = urlparse(url)
    return p.scheme == "https" and p.hostname in HOSTS and not p.username and not p.password and p.port in (None, 443)

class Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.links = []
        self.hidden = 0
    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.hidden += 1
        if tag == "a":
            self.links.append(dict(attrs).get("href", ""))
    def handle_endtag(self, tag):
        if tag in ("script", "style") and self.hidden:
            self.hidden -= 1
    def handle_data(self, data):
        if not self.hidden and data.strip():
            self.parts.append(data.strip())

def read(url):
    if not allowed(url):
        raise ValueError("Origem não oficial")
    with urlopen(Request(url, headers={"User-Agent": "previsaors/2.1"}), timeout=12) as resp:
        if not allowed(resp.geturl()):
            raise ValueError("Redirecionamento não oficial")
        raw = resp.read(2_000_001)
        if len(raw) > 2_000_000:
            raise ValueError("Página excedeu limite")
    p = Page()
    p.feed(raw.decode("utf-8", errors="replace"))
    return p

def article(url, page, now, cities):
    if not allowed(url):
        return None
    # Isola o corpo antes dos cartões de avisos relacionados.
    raw = " ".join(page.parts)
    pub = re.search(r"Publicação:\s*(\d{1,2})/(\d{1,2})/(\d{4})\s*às\s*(\d{1,2})h(\d{2})", raw, re.I)
    if not pub:
        return None
    try:
        day, month, year, hh, mm = map(int, pub.groups())
        start = datetime(year, month, day, hh, mm, tzinfo=TZ)
    except ValueError:
        return None
    if start > now or start < now - timedelta(days=7):
        return None
    body = re.split(r"Avisos e alertas|Mais Avisos|Últimas Notícias", raw[pub.end():], maxsplit=1, flags=re.I)[0]
    txt = fold(body)
    if not re.search(r"defesa civil\s+alerta", txt):
        return None
    validity = re.search(r"(?:validade|valido|valida)\s+ate\s+(?:as\s+)?(\d{1,2})h(\d{2})?\s+(?:do\s+dia\s+|de\s+|dia\s+)?(\d{1,2})(?:\s+de\s+([a-z]+)|/(\d{1,2}))?", txt)
    if not validity:
        return None
    h, minute, d, mon, mon_num = validity.groups()
    if mon and mon not in MONTHS:
        return None
    mo = int(mon_num) if mon_num else MONTHS.get(mon, start.month)
    y = start.year + int(mo < start.month)
    try:
        end = datetime(y, mo, int(d), int(h), int(minute or 0), tzinfo=TZ)
    except ValueError:
        return None
    if not start < end or end <= now or end - start > timedelta(days=7):
        return None
    # Classificação somente a partir de palavras expressas no aviso.
    if re.search(r"risco\s+muito\s+alto|alerta\s+vermelho|condicao\s+extrema", txt):
        sev = "Grande perigo"
    elif re.search(r"risco\s+alto|alerta\s+laranja|condicao\s+severa", txt):
        sev = "Perigo"
    elif re.search(r"risco\s+moderado|alerta\s+amarelo", txt):
        sev = "Perigo potencial"
    else:
        return None
    hazard = next((label for key, label in HAZARDS if key in txt), None)
    if not hazard:
        return None
    # Municípios somente no enunciado do alerta, antes de validade/orientações.
    location_text = txt[:validity.start()]
    codes = sorted(code for code, name in cities.items()
                   if len(name) >= 4 and re.search(r"\b" + re.escape(fold(name)) + r"\b", location_text))
    if not codes:
        return None
    names = [cities[c] for c in codes]
    # Evita copiar o portal inteiro para a voz; usa a condição e localidade.
    risk = re.search(r"risco\s+muito\s+alto|risco\s+alto|risco\s+moderado|condicao\s+severa|condicao\s+extrema", txt)
    risk_label = risk.group(0) if risk else ""
    river = " do Rio Uruguai" if "rio uruguai" in location_text and hazard == "Inundação" else ""
    instructions = "Evite áreas inundáveis." if "evite areas inundaveis" in txt else ""
    return dict(id_aviso="dc-rs:" + urlparse(url).path.strip("/"), tipo=hazard + river,
                severidade=sev, inicio=start.isoformat(), fim=end.isoformat(),
                municipios_rs=len(codes), geocodes_rs=codes, municipios_texto="",
                riscos=(risk_label.capitalize() + " de " + hazard.lower() + river + " em " + ", ".join(names)) if risk_label else "",
                instrucoes=instructions, fonte=url, orgao="Defesa Civil RS")

def consultar_portal(now):
    cities = json.loads((Path(__file__).resolve().parents[1] / "data/municipios_rs.json").read_text(encoding="utf-8"))["municipios"]
    urls = []
    status = "ok"
    try:
        p = read(HOME)
        urls = [urljoin(HOME, h) for h in p.links if "defesa-civil-alerta" in h.casefold()]
    except Exception:
        status = "indisponivel"
    if now.date().isoformat() <= "2026-11-30":
        urls.insert(0, EXTRA)
    # Mesmo artigo com www ou sem www: uma única consulta.
    unique = {}
    for u in urls:
        if allowed(u):
            unique.setdefault(urlparse(u).path, u)
    def get(u):
        try:
            return article(u, read(u), now, cities)
        except Exception:
            return None
    with ThreadPoolExecutor(max_workers=4) as pool:
        avisos = [a for a in pool.map(get, list(unique.values())[:15]) if a]
    return avisos, status
