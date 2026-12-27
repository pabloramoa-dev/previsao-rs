"""Regressão: o quadro detalhado precisa existir no compositor de produção."""
import re
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hyperframes"))
from compor import cena_quadro

def test_quadros_hyperframes_usam_todos_os_indicadores():
    cidades = [dict(nome="Niterói", min=21, max=29, prob_chuva=65, chuva_mm=2.5, vento_kmh=33),
               dict(nome="Baixada", min=22, max=31)]
    p = dict(ceu="sol", dur=10)
    c = dict(id="quadro", tipo="quadro", ini=0, batidas=[0])
    b = [dict(dados=dict(cidades=cidades, titulo="HOJE NA REGIÃO"))]
    html = cena_quadro(p, c, b)
    for value in ("NITERÓI", "BAIXADA", "21°", "29°", "65%", "2,5 mm", "33 km/h", "CHUVA", "VOLUME", "RAJADAS"):
        assert value in html
    # Verifica a coluna por cidade, sem contar traços em outros indicadores.
    assert re.findall(r'class="qd-chuva">([^<]+)</span>', html) == ["2,5", "—"]
    assert "CHUVA (mm)" in html
    assert "None" not in html and "nan" not in html


def test_quadro_mostra_seis_regioes_sem_ocultar_zona_norte():
    cidades = [dict(nome=n, min=21, max=30) for n in
               ("Niterói", "Centro do Rio", "Zona Sul", "Zona Norte", "Baixada", "Campo Grande")]
    p = dict(ceu="sol", dur=10)
    c = dict(id="quadro", tipo="quadro", ini=0, batidas=[0])
    b = [dict(dados=dict(cidades=cidades, titulo="HOJE NA REGIÃO"))]
    html = cena_quadro(p, c, b)
    assert "AS 6 REGIÕES" in html
    assert html.count('class="qd-linha"') == 6
    assert "ZONA NORTE" in html


def test_quadro_rs_distingue_temperaturas_da_cidade_e_da_regiao():
    cidades = [dict(nome="Balneário Pinhal", regiao="Litoral Norte e Médio",
                    min=21, max=27, chuva_mm=4.8,
                    faixa_regional="19°–32° · 23 municípios")]
    p = dict(ceu="sol", dur=10)
    c = dict(id="quadro", tipo="quadro", ini=0, batidas=[0])
    b = [dict(dados=dict(cidades=cidades, titulo="HOJE"))]
    html = cena_quadro(p, c, b)
    for value in ("CIDADES-BASE", "VALORES DA CIDADE", "REGIÃO:",
                  "FAIXA REGIONAL:", "CHUVA (mm)", "19°–32° · 23 municípios",
                  "21°", "27°", 'class="qd-chuva">4,8</span>'):
        assert value in html


def test_coluna_chuva_distingue_zero_de_dado_indisponivel():
    cidades = [dict(nome=f"Cidade {i}", min=20, max=30, chuva_mm=valor)
               for i, valor in enumerate((0, None, float("nan"), float("inf"), True))]
    html = cena_quadro(dict(ceu="sol", dur=10),
                       dict(id="quadro", tipo="quadro", ini=0, batidas=[0]),
                       [dict(dados=dict(cidades=cidades))])
    assert re.findall(r'class="qd-chuva">([^<]+)</span>', html) == ["0,0", "—", "—", "—", "—"]


def test_animacao_da_chuva_nao_atinge_coluna_de_mm_do_quadro():
    """A gota caindo do cenário não pode pegar a célula .qd-chuva do quadro."""
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "hyperframes" / "compor.py").read_text(encoding="utf-8")
    assert "querySelectorAll(\"[class$='-chuva']\")" not in src
    assert "querySelectorAll(\"svg g[class$='-chuva']\")" in src


def test_doze_cidades_em_duas_paginas_de_seis():
    from html.parser import HTMLParser

    class Paginas(HTMLParser):
        def __init__(self):
            super().__init__()
            self.contagens = []

        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            if attrs.get('class') == 'qd-pagina':
                self.contagens.append(0)
            if attrs.get('class') == 'qd-linha':
                self.contagens[-1] += 1

    cidades = [dict(nome=f'Município {i}', min=20, max=30) for i in range(12)]
    html = cena_quadro(dict(ceu='sol', dur=20),
                       dict(id='quadro', tipo='quadro', ini=0, batidas=[0]),
                       [dict(dados=dict(cidades=cidades))])
    paginas = Paginas()
    paginas.feed(html)
    assert paginas.contagens == [6, 6]
    assert 'PÁGINA 1 DE 2' in html and 'PÁGINA 2 DE 2' in html
    for i in range(12):
        assert f'MUNICÍPIO {i}<' in html
