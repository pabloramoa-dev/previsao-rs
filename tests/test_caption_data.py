from src.previsao.publish.caption import linha_data


def test_data_hoje_e_amanha():
    snap = {"generated_at": "2026-12-17T05:40:00-03:00",
            "forecast": {"today": {"date": "2026-12-17"}, "tomorrow": {"date": "2026-12-18"}}}
    assert linha_data(snap, "antes_de_sair") == "📅 Quinta-feira, 17/12"
    assert linha_data(snap, "amanha_no_estado") == "📅 Sexta-feira, 18/12"
    assert linha_data(snap, "fim_de_semana") is None


def test_sem_data_de_amanha_nao_inventa():
    assert linha_data({"generated_at": "2026-12-17T17:00:00-03:00", "forecast": {}}, "amanha_no_estado") is None
