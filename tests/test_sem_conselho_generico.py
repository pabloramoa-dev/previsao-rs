"""24/12/2026: o RS informa a umidade, sem conselho genérico de exercício."""
from src.previsao.editorial import boletim_util as B


def test_tempo_seco_so_informa_a_umidade(monkeypatch):
    monkeypatch.setattr(B, "hora_agora", lambda: 6)
    loc = {"id": "charqueadas", "name": "Charqueadas", "zone": "x", "min_c": 26, "max_c": 34,
           "rain_mm": 0, "inmet": {"umidade_min": 30}}
    snap = {"forecast": {"today": {"date": "2026-12-24", "locations": [loc]}}}
    cidades = [{"id": "charqueadas", "nome": "Charqueadas", "min": 26, "max": 34, "chuva_mm": 0}]
    textos = [t for b in B.batidas_util(snap, False, cidades) for t in (b["fala"], b["legenda"])]
    assert any("Tempo seco: umidade de até 30" in t for t in textos)
    assert not any("exercício" in t.lower() for t in textos)
