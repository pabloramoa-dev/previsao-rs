from pathlib import Path
import subprocess, os, sys
ROOT=Path(__file__).resolve().parents[1]

def test_cadastro_integral_e_12_regioes():
    code = "from src.previsao.editorial.cobertura_integral_rs import cadastro, relatorio, representantes\n\ndef check():\n    p=cadastro()\n    assert len(p)==len({x['ibge'] for x in p})==497\n    dia='2026-11-30'\n    raw={'daily':{'time':[dia],'temperature_2m_min':[15],'temperature_2m_max':[28],'precipitation_sum':[0]}}\n    points={x['id']:raw for x in p}\n    r=relatorio(p,points,dia)\n    assert r['validos']==497 and len(r['regioes'])==12\n    assert sum(x['total'] for x in r['regioes'])==497\n    assert len(representantes(p,points,dia,100))==12\n    points.pop(p[-1]['id'])\n    assert relatorio(p,points,dia)['validos']==496\n\ncheck()\n"
    r=subprocess.run([sys.executable,'-c',code],cwd=ROOT,env=dict(os.environ,PREVISAO_CONFIG_DIR=str(ROOT/'config')),capture_output=True,text=True)
    assert r.returncode==0,r.stdout+r.stderr
