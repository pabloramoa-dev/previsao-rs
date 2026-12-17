"""Diagnóstico das credenciais da Meta e trava de autorização.

Comandos:
    python -m scripts.meta_credenciais verificar   # consulta só leitura
    python -m scripts.meta_credenciais travado     # sai 0 se houver trava ativa

`verificar`:
  - identifica a família do token (facebook/instagram) sem revelá-lo;
  - confirma que IG_USER_ID responde com o @ esperado;
  - sucesso  -> remove data/meta_auth_bloqueio.json (se existir) e sai 0;
  - erro de autorização (token anulado, permissão, app bloqueado) -> grava a
    trava data/meta_auth_bloqueio.json, emite aviso administrativo e sai 3;
  - outro erro (rede, 5xx) -> aviso e sai 4, SEM gravar trava.

Com a trava ativa, os disparos automáticos (cron, cron-job.org, resgate) não
falam com a Meta: um erro de autorização não se resolve repetindo, e insistir
pode restringir a conta. A trava só sai quando o Health confirmar a conta.
Nada aqui imprime token, URL com token ou mensagem crua do requests.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

TRAVA = Path("data/meta_auth_bloqueio.json")


def _resumo(texto: str) -> None:
    caminho = os.environ.get("GITHUB_STEP_SUMMARY")
    if caminho:
        with open(caminho, "a", encoding="utf-8") as f:
            f.write(texto + "\n")


def ler_trava() -> dict | None:
    if not TRAVA.exists():
        return None
    try:
        dados = json.loads(TRAVA.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"status": "bloqueado", "motivo": "arquivo de trava ilegível"}
    return dados if dados.get("status") == "bloqueado" else None


def bloquear(relatorio, erro):
    relatorio.update(status="bloqueado", erro={"http": erro.http, "code": erro.code,
                                               "subcode": erro.subcode})
    TRAVA.parent.mkdir(parents=True, exist_ok=True)
    TRAVA.write_text(json.dumps(relatorio, indent=2) + "\n", encoding="utf-8")
    aviso = (f"@previsaors bloqueado em {relatorio['etapa']} (Meta {erro.code}). "
             "Confira o acesso do aplicativo e do usuário ao ativo, leitura e publicação. "
             "Após corrigir, execute o Health antes de repetir.")
    print("::error title=Autorização Meta recusada::" + aviso)
    _resumo(aviso)
    return 3


# Token de usuário do sistema com o Instagram atribuído no BM não precisa de pages_*.
ESCOPOS_FACEBOOK = ("instagram_basic", "instagram_content_publish")


def _no_alvo(granulares: dict, escopo: str, alvo: str) -> bool:
    ids = granulares.get(escopo)
    return not ids or alvo in ids


def inspecionar_token(token: str, versao: str) -> dict:
    """Metadados do token via /debug_token, sem nunca imprimir o token.

    Devolve app, tipo, validade, escopos e os IDs-alvo dos escopos granulares
    (IDs de contas, não segredos). Falha aqui nunca trava: é só diagnóstico."""
    import requests
    info: dict = {}
    if not token.startswith("EAA"):
        return {"debug_token": "não aplicável à família do token"}
    try:
        r = requests.get(f"https://graph.facebook.com/{versao}/debug_token",
                         params={"input_token": token, "access_token": token},
                         timeout=30, allow_redirects=False)
        corpo = r.json()
        dados = corpo.get("data") if isinstance(corpo, dict) else None
    except (requests.RequestException, ValueError) as exc:
        return {"debug_token": f"indisponível ({type(exc).__name__})"}
    if not isinstance(dados, dict) or not dados:
        erro = corpo.get("error") if isinstance(corpo, dict) else None
        saida = {"debug_token": f"sem dados (HTTP {r.status_code})"}
        if isinstance(erro, dict):
            from src.previsao.publish import instagram as ig
            saida.update(code=erro.get("code"), subcode=erro.get("error_subcode"),
                         tipo_erro=erro.get("type"),
                         mensagem=ig.sanitize(str(erro.get("message", "")))[:200])
        return saida
    escopos = sorted(dados.get("scopes") or [])
    alvo_ig = os.environ.get("IG_USER_ID", "")
    granulares = {g.get("scope"): sorted(map(str, g.get("target_ids") or []))
                  for g in dados.get("granular_scopes") or [] if g.get("scope")}
    info.update(
        app_id=str(dados.get("app_id", "")),
        app_esperado=os.environ.get("META_APP_ID") or None,
        tipo=dados.get("type"),
        valido=bool(dados.get("is_valid")),
        expira_em=dados.get("expires_at") or 0,
        acesso_dados_expira_em=dados.get("data_access_expires_at") or 0,
        escopos=escopos,
        escopos_ausentes=[s for s in ESCOPOS_FACEBOOK if s not in escopos],
        granulares=granulares,
        # Lista de alvos vazia = escopo vale para todos os ativos atribuídos.
        ig_no_alvo_instagram_basic=_no_alvo(granulares, "instagram_basic", alvo_ig),
        ig_no_alvo_content_publish=_no_alvo(granulares, "instagram_content_publish", alvo_ig),
    )
    if info["app_esperado"] and info["app_id"] != info["app_esperado"]:
        info["alerta"] = "token emitido por outro app"
    return info


def verificar() -> int:
    import requests
    from src.previsao.publish import instagram as ig

    token = os.environ.get("IG_ACCESS_TOKEN", "")
    familia = ig.token_family(token)
    versao = os.environ.get("META_GRAPH_VERSION") or "v26.0"
    relatorio = {"familia_token": familia, "host": ig.base_url(versao, token).split("/")[2],
                 "verificado_em": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    token_info = inspecionar_token(token, versao) if token else {}
    print(json.dumps({"token_metadados": token_info}, ensure_ascii=False))
    _resumo("## Metadados do token (sem o valor)\n\n```json\n"
            + json.dumps(token_info, ensure_ascii=False, indent=2) + "\n```")
    try:
        relatorio.update(versao=versao, etapa="destino")
        destino = ig.verify_destination()
        if destino["username"].casefold() != "previsaors":
            raise RuntimeError("Conta diferente de @previsaors")
        user, token, version, _ = ig._cfg()
        for edge, params in (
            ("media", {"fields": "id,caption,timestamp", "limit": "25"}),
            ("content_publishing_limit", {"fields": "quota_usage"}),
        ):
            relatorio["etapa"] = edge
            response = requests.get(f"{ig.base_url(version, token)}/{user}/{edge}",
                                    headers=ig._auth(token), params=params,
                                    timeout=30, allow_redirects=False)
            rows = ig.check(response).get("data")
            if not isinstance(rows, list) or (edge == "content_publishing_limit"
                                              and (not rows or "quota_usage" not in rows[0])):
                raise ig.MetaError(response.status_code, mensagem="Resposta inesperada")
        relatorio["etapa"] = "consultas_ok"
    except ig.MetaAuthError as erro:
        return bloquear(relatorio, erro)
    except (ig.MetaError, requests.RequestException) as erro:
        relatorio.update(status="inconclusivo", motivo=type(erro).__name__)
        print(json.dumps(relatorio, ensure_ascii=False))
        print("::warning::Consulta à Meta inconclusiva (não é erro de autorização); trava não alterada.")
        return 4
    except RuntimeError as erro:
        # destino divergente: tão grave quanto autorização — trava.
        relatorio.update(status="bloqueado", erro={"mensagem": ig.sanitize(str(erro))})
        TRAVA.parent.mkdir(parents=True, exist_ok=True)
        TRAVA.write_text(json.dumps(relatorio, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(relatorio, ensure_ascii=False))
        print("::error title=AVISO ADMINISTRATIVO — destino não confirmado::Publicações suspensas.")
        return 3
    relatorio.update(status="verified", username=destino.get("username"))
    if TRAVA.exists():
        TRAVA.unlink()
        relatorio["trava_removida"] = True
    print(json.dumps(relatorio, ensure_ascii=False))
    _resumo("## ✅ Credenciais da Meta verificadas\n\n```json\n"
            + json.dumps(relatorio, ensure_ascii=False, indent=2) + "\n```")
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    cmd = argv[0] if argv else "verificar"
    if cmd == "travado":
        trava = ler_trava()
        if trava:
            print("::error title=Publicação suspensa::Trava de autorização ativa desde "
                  f"{trava.get('verificado_em','?')}: {json.dumps(trava.get('erro', {}), ensure_ascii=False)}")
            return 0
        return 1
    if cmd == "verificar":
        return verificar()
    print("uso: verificar | travado")
    return 2


if __name__ == "__main__":
    sys.path.insert(0, ".")
    raise SystemExit(main())
