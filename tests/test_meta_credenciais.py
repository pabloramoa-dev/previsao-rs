import json
import pytest
import requests

from src.previsao.publish import instagram as ig
from scripts import meta_credenciais as mc


class Resp:
    def __init__(self, status, corpo):
        self.status_code, self._c = status, corpo
        self.ok = 200 <= status < 300
    def json(self):
        return self._c


def test_familia_e_host():
    assert ig.token_family("EAAxyz") == "facebook"
    assert ig.token_family("IGAAxyz") == "instagram"
    assert ig.base_url("v26.0", "EAAabc").startswith("https://graph.facebook.com/")
    assert ig.base_url("v26.0", "IGAAabc").startswith("https://graph.instagram.com/")


def test_oauth_200_vira_auth_error_sem_token():
    r = Resp(400, {"error": {"code": 200, "type": "OAuthException",
                             "message": "API access blocked. EAAAAAAAAAAAAAAAAAAAA1234"}})
    with pytest.raises(ig.MetaAuthError) as e:
        ig.check(r)
    assert "EAAAAAAAAA" not in str(e.value) and "[token]" in str(e.value)


def test_400_de_upload_nao_e_auth():
    r = Resp(400, {"error": {"code": 100, "type": "OAuthException", "message": "Invalid parameter"}})
    with pytest.raises(ig.MetaError) as e:
        ig.check(r)
    assert not isinstance(e.value, ig.MetaAuthError)


def _env(monkeypatch):
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.setenv("IG_USER_ID", "123")
    monkeypatch.setenv("IG_ACCESS_TOKEN", "EAAteste")
    monkeypatch.setenv("EXPECTED_IG_USERNAME", "previsaors")


def test_trava_gravada_e_removida(tmp_path, monkeypatch):
    _env(monkeypatch)
    monkeypatch.setattr(mc, "TRAVA", tmp_path / "trava.json")
    monkeypatch.setattr(requests, "get", lambda *a, **k: Resp(400, {"error": {"code": 200, "type": "OAuthException", "message": "API access blocked."}}))
    assert mc.verificar() == 3
    dados = json.loads((tmp_path / "trava.json").read_text())
    assert dados["status"] == "bloqueado" and dados["erro"]["code"] == 200
    assert mc.main(["travado"]) == 0
    monkeypatch.setattr(requests, "get", lambda *a, **k: Resp(200, {"id": "123", "username": "previsaors", "data": [{"quota_usage": 0}]}))
    assert mc.verificar() == 0
    assert not (tmp_path / "trava.json").exists()
    assert mc.main(["travado"]) == 1


def test_erro_de_rede_nao_trava(tmp_path, monkeypatch):
    _env(monkeypatch)
    monkeypatch.setattr(mc, "TRAVA", tmp_path / "trava.json")
    def boom(*a, **k):
        raise requests.ConnectionError("x")
    monkeypatch.setattr(requests, "get", boom)
    assert mc.verificar() == 4
    assert not (tmp_path / "trava.json").exists()


@pytest.mark.parametrize("edge", ["media", "content_publishing_limit"])
def test_negado_antes_do_render(edge, tmp_path, monkeypatch):
    _env(monkeypatch)
    monkeypatch.setattr(mc, "TRAVA", tmp_path / "trava.json")
    calls = []

    def get(url, **kwargs):
        calls.append(url.split("/")[-1])
        if calls[-1] == edge:
            return Resp(400, {"error": {"code": 10, "message": "EAAteste"}})
        return Resp(200, {"id": "123", "username": "previsaors", "data": []})

    monkeypatch.setattr(requests, "get", get)
    assert mc.verificar() == 3
    assert mc.ler_trava()["etapa"] == edge
    assert "EAAteste" not in mc.TRAVA.read_text()
    assert calls[-1] == edge and calls.count(edge) == 1


def test_inspecionar_token_sem_vazar(monkeypatch):
    monkeypatch.setenv("IG_USER_ID", "123")
    monkeypatch.setenv("META_APP_ID", "999")
    corpo = {"data": {"app_id": "111", "type": "SYSTEM_USER", "is_valid": True, "expires_at": 0,
                      "scopes": ["instagram_content_publish", "public_profile"],
                      "granular_scopes": [{"scope": "instagram_content_publish", "target_ids": ["456"]}]}}
    monkeypatch.setattr(requests, "get", lambda *a, **k: Resp(200, corpo))
    info = mc.inspecionar_token("EAAsegredo", "v26.0")
    assert info["escopos_ausentes"] == ["instagram_basic"]
    assert info["ig_no_alvo_content_publish"] is False
    assert info["alerta"] == "token emitido por outro app"
    assert "EAAsegredo" not in json.dumps(info)


def test_inspecionar_token_ignora_familia_instagram():
    assert "não aplicável" in mc.inspecionar_token("IGAAxyz", "v26.0")["debug_token"]


def test_alvo_vazio_vale_para_todos():
    assert mc._no_alvo({"instagram_basic": []}, "instagram_basic", "123")
    assert not mc._no_alvo({"instagram_basic": ["9"]}, "instagram_basic", "123")
