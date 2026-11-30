from src.previsao.editorial.cobertura_integral_rs import cadastro, relatorio, representantes

def test_cadastro_integral_e_12_regioes():
    p=cadastro()
    assert len(p)==len({x['ibge'] for x in p})==497
    dia='2026-11-30'
    raw={'daily':{'time':[dia],'temperature_2m_min':[15],'temperature_2m_max':[28],'precipitation_sum':[0]}}
    points={x['id']:raw for x in p}
    r=relatorio(p,points,dia)
    assert r['validos']==497 and len(r['regioes'])==12
    assert sum(x['total'] for x in r['regioes'])==497
    assert len(representantes(p,points,dia,100))==12
    points.pop(p[-1]['id'])
    assert relatorio(p,points,dia)['validos']==496
