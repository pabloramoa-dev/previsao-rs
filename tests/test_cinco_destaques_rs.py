import pytest
from src.previsao.editorial.boletim_util import fala_cinco_cidades, batidas_util
from src.previsao.editorial.duracao import cortar_para_janela


def cidades():
    return [dict(id=str(i), nome=f'Cidade {i}', min=20, max=30+i,
                 chuva_mm=0, regiao=None) for i in range(7)]


def test_calor_ordem_e_limite():
    fala = fala_cinco_cidades(cidades())
    assert [fala.index(f'Cidade {i}') for i in range(6, 1, -1)] == sorted(fala.index(f'Cidade {i}') for i in range(6, 1, -1))
    assert 'Cidade 0' not in fala and 'Cidade 1' not in fala
    assert fala.startswith('Máximas: Cidade 6, 36 graus; Cidade 5, 35;')


def test_chuva_ordem_e_valores():
    rows = cidades()
    for i, c in enumerate(rows):
        c['chuva_mm'] = 70-i*10
    fala = fala_cinco_cidades(rows)
    assert fala == ('Chuva prevista: Cidade 0, 70 milímetros; Cidade 1, 60; '
                    'Cidade 2, 50; Cidade 3, 40; Cidade 4, 30.')
    assert 'Cidade 5' not in fala and 'Cidade 6' not in fala


def test_misto_deduplicacao_e_ausentes():
    rows = cidades()
    rows[0]['chuva_mm'] = 12.5
    rows[1]['chuva_mm'] = float('nan')
    fala = fala_cinco_cidades(rows + [rows[0]])
    assert fala.startswith('Chuva prevista: Cidade 0, 12,5 milímetros. Máximas: ')
    assert fala.count('Cidade 0') == 1
    assert fala.count('Cidade ') == 5
    assert 'nan' not in fala
    assert fala_cinco_cidades(rows[:2]).count('Cidade ') == 2


@pytest.mark.parametrize('amanha', [False, True])
def test_roteiro_sem_uv_hidratacao_e_com_cinco_no_quadro(amanha):
    rows = cidades()
    locs = [dict(id=c['id'], name=c['nome'], min_c=c['min'], max_c=c['max'],
                 apparent_max_c=42, rain_mm=0, uv_index_max=14) for c in rows]
    bloco = dict(date='2026-12-21', locations=locs)
    snap = dict(forecast=dict(today=bloco, tomorrow=bloco))
    beats = batidas_util(snap, amanha, rows)
    fala = ' '.join(b['fala'] for b in beats).lower()
    assert not any(x in fala for x in ('ultravioleta', 'índice uv', 'beba água', 'protetor'))
    quadro = next(b for b in beats if b['tipo'] == 'resumo')
    assert quadro['fala'].count('Cidade ') == 5
    assert len(quadro['dados']['cidades']) == 7
    restantes, _ = cortar_para_janela(beats, [12]*len(beats))
    assert quadro in restantes
