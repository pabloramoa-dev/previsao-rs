"""Publicador independente do Story noturno (nunca toca no Reel).

Uso no Actions: python -m scripts.publicar_story_independente output/STORY.mp4

Ordem de segurança:
 1. confirma a conta (id + @ esperado) e a janela editorial (data e PRAZO);
 2. lê o recibo data/story_noite/<data>.json; se já tem media_id, encerra;
 3. consulta todos os containers do recibo (status_code e descrição);
    PUBLISHED -> só reconcilia, sem envio; FINISHED -> reaproveita o container;
 4. lista os Stories ativos da conta; se já existe Story desde 18h da edição,
    não envia nada (reconciliação manual);
 5. só com PUBLICAR=true e uma única tentativa independente por edição:
    cria UM container resumível, envia o MP4 otimizado, espera FINISHED,
    publica e grava o media_id devolvido pela Meta.
Qualquer HTTP 4xx encerra sem repetir. Nada imprime token.
"""
from __future__ import annotations

import base64
import json
import os
import re
import sys
import time
from datetime import datetime, time as hora
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import requests

FUSO = ZoneInfo("America/Sao_Paulo")


def limpo(texto) -> str:
    texto = re.sub(r"(EAA|IGAA)[A-Za-z0-9_\-]{8,}", "[token]", str(texto or ""))
    return re.sub(r"access_token=[^&\s]+", "access_token=[token]", texto)[:300]


class Rejeitado(SystemExit):
    pass


def checked(r: requests.Response, contexto: str) -> dict:
    if r.ok:
        try:
            return r.json()
        except ValueError:
            return {}
    try:
        corpo = r.json()
    except ValueError:
        corpo = {"texto": r.text[:300]}
    e = corpo.get("error") or corpo.get("debug_info") or corpo
    detalhe = {"contexto": contexto, "http": r.status_code}
    if isinstance(e, dict):
        for k in ("code", "error_subcode", "type", "is_transient"):
            if k in e:
                detalhe[k] = e[k]
        for k in ("message", "error_user_title", "error_user_msg", "retriable", "texto"):
            if e.get(k):
                detalhe[k] = limpo(e[k])
    print("::error::Rejeitado pela Meta/GitHub:", json.dumps(detalhe, ensure_ascii=False))
    raise Rejeitado("Requisição rejeitada; sem nova tentativa automática.")


def resumo(texto: str) -> None:
    caminho = os.environ.get("GITHUB_STEP_SUMMARY")
    if caminho:
        with open(caminho, "a", encoding="utf-8") as f:
            f.write(texto + "\n")


def main(argv: list[str]) -> int:
    video = Path(argv[0])
    user = os.environ["IG_USER_ID"].strip()
    token = os.environ["IG_ACCESS_TOKEN"].strip()
    versao = os.environ.get("META_GRAPH_VERSION") or "v26.0"
    esperado = (os.environ.get("EXPECTED_IG_USERNAME") or "previsaors").lstrip("@").casefold()
    publicar = os.environ.get("PUBLICAR", "false") == "true"
    dia = os.environ["DATA_EDICAO"]
    prazo = hora(*map(int, os.environ.get("PRAZO", "22:45").split(":")))
    host = "graph.instagram.com" if token.startswith("IG") else "graph.facebook.com"
    base = f"https://{host}/{versao}"
    auth = {"Authorization": "Bearer " + token}

    def get(caminho, campos):
        return checked(requests.get(f"{base}/{caminho}", headers=auth, params={"fields": campos},
                                    timeout=30, allow_redirects=False), "GET " + caminho.split("/")[-1])

    def post(caminho, dados):
        return checked(requests.post(f"{base}/{caminho}", headers=auth, data=dados,
                                     timeout=60, allow_redirects=False), "POST " + caminho.split("/")[-1])

    conta = get(user, "id,username")
    if str(conta.get("id")) != user or str(conta.get("username", "")).casefold() != esperado:
        raise SystemExit("Conta divergente; nada enviado.")
    print("conta_confirmada=@" + conta["username"])

    # recibo
    repo = os.environ["GITHUB_REPOSITORY"]
    gh = f"https://api.github.com/repos/{repo}/contents/data/story_noite/{dia}.json"
    ga = {"Authorization": "Bearer " + os.environ["GH_TOKEN"], "Accept": "application/vnd.github+json"}
    r = requests.get(gh, headers=ga, params={"ref": "main"}, timeout=30)
    if r.status_code == 404:
        estado, sha = {"date": dia, "status": "missing"}, None
    else:
        rec = checked(r, "recibo")
        estado, sha = json.loads(base64.b64decode(rec["content"])), rec["sha"]
    print("recibo:", json.dumps(estado, ensure_ascii=False))
    if estado.get("status") == "published" and estado.get("media_id"):
        print("Story já confirmado pela Meta, media_id:", estado["media_id"])
        return 0

    def salvar():
        nonlocal sha
        corpo = {"message": f"Recibo Story independente {dia} [skip ci]", "branch": "main",
                 "content": base64.b64encode(json.dumps(estado, ensure_ascii=False).encode()).decode()}
        if sha:
            corpo["sha"] = sha
        sha = checked(requests.put(gh, headers=ga, json=corpo, timeout=30), "salvar recibo")["content"]["sha"]

    # containers já criados
    ids = []
    for chave in ("container", "previous_container"):
        v = str(estado.get(chave) or "")
        if v.isdecimal() and v not in ids:
            ids.append(v)
    ids += [c for c in estado.get("containers_historico", []) if c not in ids]
    estados = {}
    for cid in ids:
        info = get(cid, "status_code,status")
        estados[cid] = info.get("status_code")
        print(json.dumps({"container": cid, "status_code": info.get("status_code"),
                          "status": limpo(info.get("status"))}, ensure_ascii=False))
    if "PUBLISHED" in estados.values():
        print("::warning::Um container já está PUBLISHED: Story provavelmente no ar; reconciliar, sem envio.")
        return 0

    # Stories ativos desde 18h da edição
    inicio = datetime.combine(datetime.fromisoformat(dia).date(), hora(18), FUSO)
    ativos = get(f"{user}/stories", "id,timestamp,media_type").get("data", [])
    recentes = [s for s in ativos if datetime.strptime(s["timestamp"], "%Y-%m-%dT%H:%M:%S%z") >= inicio]
    print("stories_ativos_desde_18h=", json.dumps(recentes))
    if recentes:
        print("::warning::Já existe Story desde 18h desta edição; não enviar outro (anti-duplicação).")
        return 0

    agora = datetime.now(FUSO)
    if agora.date().isoformat() != dia or agora.time() > prazo:
        print(f"Fora da janela editorial ({dia} até {prazo:%H:%M}); previsão vencida, nada enviado.")
        return 0
    if not publicar:
        print("DIAGNÓSTICO: nenhum envio (publicar=false).")
        return 0
    if estado.get("independent_attempt"):
        raise SystemExit("Tentativa independente já usada nesta edição; não repetir.")

    estado.update(independent_attempt=os.environ.get("GITHUB_RUN_ID", "local"),
                  containers_historico=ids)
    finished = [c for c, s in estados.items() if s == "FINISHED"]
    if finished:
        cid = finished[0]
        print("Reaproveitando container FINISHED:", cid)
    else:
        if any(s == "IN_PROGRESS" for s in estados.values()):
            print("Containers anteriores IN_PROGRESS sem upload aceito: não publicáveis; criando um novo único.")
        estado.update(status="creating")
        salvar()
        cont = post(f"{user}/media", {"media_type": "STORIES", "upload_type": "resumable"})
        cid, uri = str(cont.get("id", "")), cont.get("uri", "")
        if not cid.isdecimal() or urlparse(uri).scheme != "https" or urlparse(uri).hostname != "rupload.facebook.com":
            raise SystemExit("Container/URI de upload inválido.")
        estado.update(container=cid, status="created", containers_historico=ids + [cid])
        salvar()
        tamanho = video.stat().st_size
        dados = video.read_bytes()
        resp = checked(requests.post(uri, headers={"Authorization": "OAuth " + token, "offset": "0",
                                                   "file_size": str(tamanho)},
                                     data=dados, timeout=300, allow_redirects=False), "upload resumível")
        print("upload:", json.dumps({k: resp.get(k) for k in ("success", "message") if k in resp}, ensure_ascii=False))
        for _ in range(36):
            info = get(cid, "status_code,status")
            st = info.get("status_code")
            if st == "FINISHED":
                break
            if st in ("ERROR", "EXPIRED", "PUBLISHED"):
                estado.update(status="container_" + st.lower())
                salvar()
                raise SystemExit("Container terminal: " + st + " — " + limpo(info.get("status")))
            time.sleep(10)
        else:
            estado.update(status="processing_timeout")
            salvar()
            raise SystemExit("Container não ficou FINISHED; sem nova tentativa.")
    estado.update(container=cid, status="publishing")
    salvar()
    mid = str(post(f"{user}/media_publish", {"creation_id": cid}).get("id", ""))
    if not mid.isdecimal():
        raise SystemExit("media_id inválido")
    confirmado = get(mid, "id,media_type,timestamp")
    estado.update(status="published", media_id=mid, confirmado=confirmado)
    salvar()
    print("STORY PUBLICADO E CONFIRMADO — media_id:", mid, json.dumps(confirmado))
    resumo(f"## Story publicado\n\n- media_id: `{mid}`\n- container: `{cid}`")
    return 0


if __name__ == "__main__":
    sys.path.insert(0, ".")
    raise SystemExit(main(sys.argv[1:]))
