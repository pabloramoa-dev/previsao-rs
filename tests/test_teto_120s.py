"""24/12/2026: dois Reels (43,8 s e 41,0 s) foram renderizados e recusados porque
o QA ainda usava 40 s, enquanto a regra do canal é de até 120 s."""
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.build_caption import finalizar

RAIZ = Path(__file__).resolve().parents[1]


def _qa(tmp_path, segundos):
    mp4 = tmp_path / "v.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=1080x1920:r=1",
                    "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono", "-t", str(segundos),
                    "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", str(mp4)], check=True)
    return subprocess.run([sys.executable, str(RAIZ / "scripts/qa_video.py"), str(mp4)],
                          capture_output=True).returncode


@pytest.mark.parametrize("segundos, passa", [(41, True), (44, True), (118, True), (125, False), (6, False)])
def test_qa_aceita_ate_120_segundos(tmp_path, segundos, passa):
    import shutil
    if not shutil.which("ffmpeg"):
        pytest.skip("sem ffmpeg")
    assert (_qa(tmp_path, segundos) == 0) is passa


def test_legenda_sem_hashtags_e_com_abertura_de_busca():
    snap = {"forecast": {"today": {"date": "2026-12-24"}, "tomorrow": {"date": "2026-12-25"}}}
    base = "Herval: 50,9 mm.\n\n@previsaors — tempo\n\n#PrevisaoRS #TempoRS"
    hoje = finalizar(base, snap, "antes_de_sair")
    assert "#" not in hoje and "@previsaors" in hoje
    assert hoje.splitlines()[0].endswith("para hoje, 24 de dezembro de 2026.")
    assert "para amanhã, 25 de dezembro de 2026" in finalizar(base, snap, "amanha_no_estado")
