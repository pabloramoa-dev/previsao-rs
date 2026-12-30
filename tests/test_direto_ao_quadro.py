"""Reel das 6h de 29/12/2026: Maçambará foi falada três vezes e o quadro só
entrou aos 23 s. Cada cidade é falada uma vez e o quadro vem logo na segunda cena.
"""
import pytest

from src.previsao.editorial import boletim_util as B
from src.previsao.editorial.formats import abertura_chuva_24h, batida

CHUVA = {'Maçambará': 65.4, 'Santa Maria': 42.6, 'São Gabriel': 27.1, 'Nova Ramada': 14.3,
         'Venâncio Aires': 11.7, 'Rio Grande': 9.2, 'Vacaria': 6.0}


def _snap(chuva=CHUVA, rajada=None):
    locs = [{'id': n, 'name': n, 'min_c': 20, 'max_c': 30, 'apparent_max_c': 34, 'rain_mm': mm,
             'wind_gust_max_kmh': rajada if i == 0 else None} for i, (n, mm) in enumerate(chuva.items())]
    bloco = {'date': '2026-12-29', 'locations': locs}
    if max(chuva.values()) >= 50:
        bloco['rain_scan_rs'] = {'pontos': [{'name': 'São Francisco de Assis', 'rain_mm': 60.1},
                                            {'name': 'São Vicente do Sul', 'rain_mm': 55.0}]}
    cidades = [{'id': n, 'nome': n, 'min': 20, 'max': 30, 'chuva_mm': mm} for n, mm in chuva.items()]
    return {'forecast': {'today': bloco, 'tomorrow': bloco}}, cidades


@pytest.fixture(autouse=True)
def _seis_horas(monkeypatch):
    monkeypatch.setattr(B, 'hora_agora', lambda: 6)


@pytest.mark.parametrize('amanha', [False, True])
@pytest.mark.parametrize('chuva', [CHUVA, dict(CHUVA, **{'Maçambará': 30.0})])
@pytest.mark.parametrize('rajada', [None, 80])
def test_quadro_logo_apos_a_abertura_e_cidade_falada_uma_vez(amanha, chuva, rajada):
    snap, cidades = _snap(chuva, rajada)
    beats = B.batidas_util(snap, amanha, cidades)
    assert beats[1]['tipo'] == 'resumo'
    fala = ' '.join(b['fala'] for b in beats).replace('Rio Grande do Sul', '')
    assert all(fala.count(n) <= 1 for n in chuva)
    assert fala.count('Maçambará') == 1
    # Continua visível no quadro, com os números dela.
    assert any(c['nome'] == 'Maçambará' for c in beats[1]['dados']['cidades'])
    assert any(b['tipo'] == 'alerta' for b in beats) == bool(rajada)


def test_abertura_de_alagamento_e_curta_e_a_legenda_lista_as_demais():
    snap, cidades = _snap()
    abre = abertura_chuva_24h(snap['forecast']['today'], 'hoje')
    assert abre['fala'] == ('Se você mora em Maçambará, São Francisco de Assis e outras cidades, preste atenção! '
                            'Até 65,4 milímetros de chuva hoje, com risco de alagamentos.')
    legenda = B.legenda_util(snap, B.batidas_util(snap, False, cidades), False)
    assert 'também em: São Vicente do Sul.' in legenda


def test_rio_grande_nao_e_rio_grande_do_sul():
    assert not B.ja_dita('Rio Grande', 'Hoje no Rio Grande do Sul: chuva.')
    assert B.ja_dita('Rio Grande', 'Chuva em Rio Grande, à tarde.')
    assert not B.ja_dita('Santa Maria', 'Em Santa Maria do Herval, sol.')


def test_aviso_do_inmet_na_abertura_tambem_conta():
    snap, cidades = _snap()
    beats = [batida('Alerta laranja, principalmente em Santa Maria e Vacaria.', 'alerta')]
    beats += B.batidas_util(snap, True, cidades)
    quadro = next(b for b in B.sem_repetir_cidades(beats) if b['tipo'] == 'resumo')
    assert not any(n in quadro['fala'] for n in ('Santa Maria', 'Vacaria', 'Maçambará'))
    assert 'São Gabriel, 27,1 milímetros' in quadro['fala']


def test_todas_ja_faladas_aponta_para_o_quadro():
    _, cidades = _snap()
    assert B.fala_cinco_cidades(cidades, ', '.join(CHUVA)) == 'Confira as outras cidades no quadro.'
