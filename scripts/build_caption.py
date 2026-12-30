"""Monta a legenda do Reel.

Com `--pauta`, a legenda segue o item que o `escolher_pauta` selecionou — o
mesmo que o render desenhou e o publicador vai marcar como publicado. Sem ele,
o texto geral do dia continua valendo.
"""
import argparse
import json
import re
from datetime import date
from pathlib import Path

from src.previsao.publish.caption import build_caption


MESES = ('janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho', 'julho', 'agosto',
         'setembro', 'outubro', 'novembro', 'dezembro')


def finalizar(texto: str, snapshot: dict, formato: str | None) -> str:
    """Regra do canal: legenda para busca, com texto corrido e SEM hashtags."""
    linhas = [re.sub(r'\s*#\w+', '', l).rstrip() for l in texto.splitlines()]
    texto = re.sub(r'\n{3,}', '\n\n', '\n'.join(linhas)).strip()
    amanha = formato == 'amanha_no_estado'
    bloco = snapshot.get('forecast', {}).get('tomorrow' if amanha else 'today') or {}
    try:
        d = date.fromisoformat(str(bloco.get('date'))[:10])
    except ValueError:
        return texto
    from src.previsao import estado
    abre = (f'Previsão do tempo {estado.em()} para {"amanhã" if amanha else "hoje"}, '
            f'{d.day} de {MESES[d.month - 1]} de {d.year}.')
    completo = f'{abre}\n\n{texto}'
    return completo if len(completo) <= 2200 else texto


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument('snapshot')
    p.add_argument('saida')
    p.add_argument('--pauta', default=None,
                   help='JSON do item da fila escolhido (output/pauta.json)')
    args = p.parse_args()

    snapshot = json.loads(Path(args.snapshot).read_text(encoding='utf-8'))
    item = None
    if args.pauta and Path(args.pauta).exists():
        item = json.loads(Path(args.pauta).read_text(encoding='utf-8'))

    saida = Path(args.saida)
    saida.parent.mkdir(parents=True, exist_ok=True)
    texto = None
    try:  # Boletim útil: a legenda repete os mesmos fatos do vídeo
        from src.previsao.editorial import boletim_util as _bu
        formato = (item or {}).get('format')
        if item and _bu.aplica(formato):
            from src.previsao.publish import caption as _cap
            assinatura = _cap.assinatura()
            tags = _cap.hashtags(formato)
            texto = _bu.legenda_util(snapshot, _bu.gerar(snapshot, formato),
                                     _bu.FORMATOS_BASE[formato], assinatura, tags)
            if len(texto) > 2200:
                texto = None
    except Exception as _erro:
        print(f'[boletim_util] legenda antiga ({_erro!r})')
    texto = finalizar(texto or build_caption(snapshot, item), snapshot, (item or {}).get('format'))
    try:  # aviso do INMET para amanhã no topo (só no Reel das 18h) e legenda sem emojis
        from alerta_completo import legenda_noite, sem_emoji
        noite = (item or {}).get('format') == 'amanha_no_estado'
        texto = legenda_noite(texto, snapshot) if noite else sem_emoji(texto)
    except Exception as _erro:
        print(f'[alerta_amanha] legenda sem o bloco de alerta ({_erro!r})')
    from previsto_confirmado import na_legenda   # alerta das 18h que aconteceu
    texto = na_legenda(texto)
    saida.write_text(texto, encoding='utf-8')
    print(saida)


if __name__ == '__main__':
    main()
