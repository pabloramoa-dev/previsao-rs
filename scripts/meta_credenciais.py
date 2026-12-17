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


def verificar() -> int:
    import requests
    from src.previsao.publish import instagram as ig

    token = os.environ.get("IG_ACCESS_TOKEN", "")
    familia = ig.token_family(token)
    versao = os.environ.get("META_GRAPH_VERSION") or "v26.0"
    relatorio = {"familia_token": familia, "host": ig.base_url(versao, token).split("/")[2],
                 "verificado_em": datetime.now(timezone.utc).isoformat(timespec="seconds")}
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
