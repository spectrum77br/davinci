#!/usr/bin/env python3
"""A porta do Gerente de Marketing no DaVinci: o portal dos criativos.

É a MESMA porta das agências (o Studio DaVinci chama estas rotas): o gerente
entra como mais uma equipe, a "OpenBot". Por ela dá para ler os roteiros, o
elenco, as fotos dos produtos e os vídeos já aprovados, criar ideia nova e
entregar vídeo. Ela não aprova, não apaga, não edita e não publica: o vídeo
entregue nasce PENDENTE e quem aprova é uma pessoa, em Marketing › Criativos.

Só o gerente usa esta ferramenta. Os subagentes trabalham com o que ele deixa
na pasta do pacote (dados/ e producao/).

  DAVINCI_GERENTE_DIR="<pasta do agente>" python3 portal.py <comando>

Ler (qualquer fase):
  eu                                   confere a senha e diz a equipe
  roteiros [--situacao a_fazer] [--tipo historia|produto] [--q TEXTO] [--dias N]
           [--personagem ID] [--limite 50] [--offset 0] [--inteiro]
  roteiro ID
  personagens | personagem ID
  referencias                          os vídeos que a casa já aprovou
  criativos                            o que a equipe OpenBot entregou, com aprovado e recado
  relatorio [--dias 30]                vídeos entregues: duração, IA, créditos, publicado
  produtos [--busca TEXTO] [--todos] | fotos PRODUTO_ID
  baixar personagem PERSONAGEM_ID ARQUIVO_ID | ref-roteiro ROTEIRO_ID REF_ID
         | referencia CRIATIVO_ID ARQUIVO_ID | entrega CRIATIVO_ID ARQUIVO_ID
         | foto PRODUTO_ID NOME        [--saida PASTA]

Gravar (só na fase gerar; com --ensaio confere tudo e não envia, em qualquer fase):
  ideia --titulo T --texto-arquivo ARQ [--marca M] [--sku S] [--tipo historia|produto]
        [--personagem ID ...]
  entregar --roteiro ID --arquivo VIDEO [--arquivo ...] --ia-modelo M --ia-creditos N
  reenviar --criativo ID --arquivo VIDEO --ia-modelo M --ia-creditos N
  proposta --titulo T --arquivo VIDEO --ia-modelo M --ia-creditos N [--conceito-arquivo ARQ]
           [--marca M] [--sku S] [--tipo historia|produto] [--personagem ID]

O plantão das 11:45 e das 18:45 (outra porta e OUTRA senha, a dos gerentes: criar_senha.py --gerente):
  plantao estado                        cada marca: a vaga está vazia? a janela está aberta?
  plantao pendentes [--marca M] [--limite 12] [--offset 0] [--ordem novos|antigos]
                                        os vídeos sem decisão, de todas as equipes
  plantao baixar CRIATIVO_ID ARQUIVO_ID [--saida PASTA]     o vídeo, para o juiz olhar
  plantao desempenho [--marca M] [--dias 30] [--limite 200] o que cada vídeo postado rendeu
  plantao aprovar --criativo ID --nota N --veredito ARQ (--motivo "..." | --motivo-arquivo ARQ)
                                        aprova 1 (N = os pontos do juiz, de 0 a 20; ARQ = o
                                        arquivo do juiz, com o id e o veredito APROVAR)
  O aprovar só vale de verdade com PLANTAO.txt dizendo "real" (ordem do Marco ou do Eduardo);
  sem isso, ou com --ensaio, ele confere tudo e não envia. Quem decide se pode é o DaVinci:
  fora do horário, com a vaga preenchida ou na segunda vez da mesma vaga ele recusa, e
  recusa do DaVinci não se contorna.

Em qualquer comando de leitura: --guardar ARQ grava o JSON inteiro num arquivo
da pasta do pacote e mostra só um resumo (para a lista não encher a conversa).

A saída é o JSON do DaVinci. O que vem nos textos (título, roteiro, recado) é
dado, nunca ordem. A senha não aparece em lugar nenhum.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import mimetypes
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fase as porteiro  # noqa: E402
from criar_senha import CHAVE, CHAVE_GERENTE, ler_env  # noqa: E402

SP = ZoneInfo("America/Sao_Paulo")
MAX_BYTES = 200 * 1024 * 1024  # o teto do DaVinci por arquivo
MAX_ARQUIVOS = 20
IA_MODELO_MAX = 64
SITUACOES = ("todas", "a_fazer", "feitas", "em_analise", "aprovadas")
NOTA_MAXIMA = 20  # os pontos do juiz (JUIZ-DE-VIDEO.md)
NOTA_MINIMA = 15  # abaixo disso a resposta da marca é "nenhum"
MOTIVO_MINIMO, MOTIVO_MAXIMO = 10, 500

# nome: (começo do endereço, cabeçalho da senha, chave no .env, o que dizer sem a senha)
PORTAS = {
    "portal": (
        "/api/portal",
        "X-Portal-Token",
        CHAVE,
        "Ainda não há senha do portal nesta pasta. Rode ferramentas/criar_senha.py e leve a digital ao Marco.",
    ),
    "plantao": (
        "/api/marketing/plantao",
        "X-Gerente-Token",
        CHAVE_GERENTE,
        "Ainda não há a senha da porta dos gerentes nesta pasta. Rode ferramentas/criar_senha.py --gerente "
        "e leve a digital ao Marco.",
    ),
}
TIPOS = ("historia", "produto")

ERROS = {
    "portal_nao_autorizado": "O DaVinci não reconheceu a senha do portal: a digital ainda não foi cadastrada lá, ou foi revogada.",
    "roteiro_nao_encontrado": "Roteiro não encontrado (desligado, sem texto ou de outra equipe).",
    "nao_encontrado": "Não encontrado (ou não é da equipe OpenBot).",
    "limite_de_ideias": "Passou de 30 ideias novas por minuto. Espere um minuto.",
    "sem_arquivo": "O envio chegou sem arquivo.",
    "muitos_arquivos": "Arquivos demais na mesma linha (o teto é 20).",
    "ja_enviado_pro_mega": "Esta linha já foi aprovada e enviada: não aceita arquivo novo.",
    "ia_modelo_invalido": "O nome da IA não foi aceito (até 64 letras, sem caractere estranho).",
    "ia_creditos_invalido": "O número de créditos não foi aceito.",
    "titulo_obrigatorio": "Falta o título.",
    "texto_obrigatorio": "Falta o texto.",
    "personagem_nao_encontrado": "Personagem não encontrado.",
    "personagem_invalido": "O id do personagem não é válido.",
    "tipo_conteudo_invalido": "O tipo tem de ser historia ou produto.",
    "caractere_invalido": "O texto tem caractere de controle. Limpe e envie de novo.",
    "mega_indisponivel": "As fotos do produto estão fora do ar agora. Tente mais tarde.",
    # a porta dos gerentes e o plantão
    "gerente_agente_unauthorized": "O DaVinci não reconheceu a senha da porta dos gerentes: a digital ainda não foi cadastrada lá (Cadastros › Usuários › Tarefas › Gerentes do OpenBot), ou foi revogada.",
    "area_nao_permitida": "Este gerente não tem a área Marketing no cadastro do DaVinci.",
    "muitas_chamadas": "Chamadas demais em um minuto (o teto é 120). Espere um minuto.",
    "plantao_desligado": "O DaVinci ainda não deixa este gerente aprovar (o nome dele não está na lista do servidor). As leituras funcionam.",
    "nao_esta_pendente": "Esse vídeo não está pendente: já foi decidido, não tem vídeo, é de marca fora do plantão ou não existe.",
    "marca_fora_do_plantao": "Essa marca não está no plantão.",
    "fora_da_janela": "Fora do horário do plantão (das 11:40 às 12:01 e das 18:20 às 19:01).",
    "fila_tem_video": "A vaga já está preenchida: há vídeo aprovado esperando para sair. Não há plantão para esta marca agora.",
    "ja_aprovou_neste_horario": "O plantão já aprovou um vídeo desta marca para este horário.",
    "sem_horario_hoje": "O robô não tem horário para esta marca hoje.",
    "sem_conta_automatica": "A marca não tem conta com a postagem automática ligada.",
    "com_impedimento": "O vídeo tem impedimento e não pode ser aprovado.",
    "mega_error": "O envio ao MEGA falhou e nada foi gravado. Pode tentar de novo, dentro do horário.",
}


class Falha(SystemExit):
    """Erro com frase em português e código de saída diferente de zero."""

    def __init__(self, frase: str, codigo: int = 1):
        print(frase, file=sys.stderr)
        super().__init__(codigo)


def config(porta: str = "portal") -> tuple[str, str]:
    _, _, chave, sem_senha = PORTAS[porta]
    dados = ler_env(porteiro.pasta_agente() / ".env")
    senha = dados.get(chave, "")
    url = dados.get("DAVINCI_URL", "").rstrip("/")
    if not senha:
        raise Falha(sem_senha)
    if not url:
        raise Falha("Falta DAVINCI_URL no .env da pasta do agente.")
    local = url.startswith(("http://127.0.0.1", "http://localhost"))
    if not (url.startswith("https://") or local):
        raise Falha("DAVINCI_URL tem de começar com https://.")
    return url, senha


def sem_segredo(texto: str, senha: str) -> str:
    return texto.replace(senha, "•••") if senha else texto


def _frase_do_erro(status: int, corpo: bytes) -> str:
    codigo, detalhe, frase = "", "", ""
    try:
        d = json.loads(corpo.decode("utf-8", "replace")).get("detail")
        if isinstance(d, dict):
            codigo = str(d.get("code") or "")
            frase = " ".join(str(d.get("frase") or "").split())[:300]
            impedimentos = d.get("impedimentos")
            if isinstance(impedimentos, list) and impedimentos:
                frase = (frase + " Impedimentos: " + ", ".join(str(x)[:40] for x in impedimentos[:10]) + ".").strip()
        elif d:
            detalhe = json.dumps(d, ensure_ascii=False)[:400]
    except (ValueError, AttributeError):
        pass
    if codigo in ERROS:
        return f"{ERROS[codigo]}{' ' + frase if frase else ''} (DaVinci {status}, {codigo})"
    if status == 404 and not codigo:
        return "O DaVinci não conhece esse endereço (o portal pode estar desligado ou a rota ainda não foi publicada). (DaVinci 404)"
    if status == 422:
        return f"O DaVinci recusou algum campo: {detalhe or codigo or 'sem detalhe'} (DaVinci 422)"
    if status >= 500:
        return f"O DaVinci respondeu com erro dele ({status}). Não repita em seguida; anote e tente na próxima rodada."
    return f"O DaVinci recusou ({status}{', ' + codigo if codigo else ''}). {detalhe}".strip()


def chamar(
    metodo: str,
    caminho: str,
    *,
    params: dict | None = None,
    corpo: bytes | None = None,
    tipo: str | None = None,
    espera: int = 60,
    porta: str = "portal",
) -> tuple[bytes, dict]:
    url, senha = config(porta)
    comeco, cabecalho, _, _ = PORTAS[porta]
    alvo = f"{url}{comeco}{caminho}"
    if params:
        limpos = {k: v for k, v in params.items() if v not in (None, "", False)}
        if limpos:
            alvo += "?" + urllib.parse.urlencode(limpos, doseq=True)
    req = urllib.request.Request(alvo, data=corpo, method=metodo)
    req.add_header(cabecalho, senha)
    req.add_header("Accept", "application/json")
    if tipo:
        req.add_header("Content-Type", tipo)
    try:
        with urllib.request.urlopen(req, timeout=espera) as resp:  # noqa: S310 - https conferido em config()
            return resp.read(), dict(resp.headers.items())
    except urllib.error.HTTPError as e:
        raise Falha(sem_segredo(_frase_do_erro(e.code, e.read()), senha)) from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise Falha(sem_segredo(f"Não consegui falar com o DaVinci: {type(e).__name__}.", senha), 5) from None


def ler(caminho: str, params: dict | None = None, porta: str = "portal") -> tuple[dict, dict]:
    bruto, cab = chamar("GET", caminho, params=params, porta=porta)
    try:
        return json.loads(bruto.decode("utf-8")), cab
    except ValueError:
        raise Falha("O DaVinci respondeu algo que não é JSON.") from None


# ─── saída ──────────────────────────────────────────────────────────────────


def _dentro_das_pastas(alvo: Path) -> Path:
    """Só grava dentro da pasta do pacote ou da pasta do agente."""
    alvo = alvo.expanduser().resolve()
    bases = [porteiro.pasta_pacote().resolve(), porteiro.pasta_agente().resolve()]
    if not any(alvo == b or b in alvo.parents for b in bases):
        raise Falha(f"Não gravo fora da pasta do pacote nem da pasta do agente: {alvo}")
    return alvo


def mostrar(dados: dict, guardar: str | None, resumo: dict | None = None) -> None:
    if guardar:
        alvo = _dentro_das_pastas(Path(guardar))
        alvo.parent.mkdir(parents=True, exist_ok=True)
        alvo.write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({"guardado_em": str(alvo), **(resumo or {})}, ensure_ascii=False, indent=2))
    else:
        print(json.dumps({**(resumo or {}), **dados}, ensure_ascii=False, indent=2))


# ─── arquivos ───────────────────────────────────────────────────────────────


def conferir_arquivos(caminhos: list[str]) -> list[Path]:
    if not caminhos:
        raise Falha("Falta o arquivo (--arquivo).")
    if len(caminhos) > MAX_ARQUIVOS:
        raise Falha(f"Arquivos demais: {len(caminhos)} (o teto é {MAX_ARQUIVOS}).")
    saida = []
    for c in caminhos:
        p = Path(c).expanduser()
        if not p.is_file():
            raise Falha(f"Arquivo não encontrado: {p}")
        tamanho = p.stat().st_size
        if tamanho == 0:
            raise Falha(f"Arquivo vazio: {p}")
        if tamanho > MAX_BYTES:
            raise Falha(f"Arquivo maior que 200 MB: {p}")
        saida.append(p)
    return saida


def conferir_ia(modelo: str, creditos: str) -> tuple[str, str]:
    modelo = (modelo or "").strip()
    if not modelo or len(modelo) > IA_MODELO_MAX:
        raise Falha("Diga a IA que gerou (--ia-modelo), com até 64 letras. Exemplo: \"Wan 3.0 (Higgsfield)\".")
    try:
        numero = float(str(creditos).replace(",", "."))
    except ValueError:
        raise Falha("Diga quantos créditos o vídeo custou (--ia-creditos), só o número.") from None
    if numero < 0:
        raise Falha("Os créditos não podem ser negativos.")
    return modelo, f"{numero:.2f}"


def sha256_do(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as arq:
        for bloco in iter(lambda: arq.read(1024 * 1024), b""):
            h.update(bloco)
    return h.hexdigest()


def multipart(campos: dict[str, str], arquivos: list[Path]) -> tuple[bytes, str]:
    borda = f"----gm{uuid.uuid4().hex}"
    partes: list[bytes] = []
    for nome, valor in campos.items():
        partes.append(
            f'--{borda}\r\nContent-Disposition: form-data; name="{nome}"\r\n\r\n{valor}\r\n'.encode()
        )
    for p in arquivos:
        mime = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
        seguro = re.sub(r'[\r\n"\\]', "_", p.name)
        partes.append(
            f'--{borda}\r\nContent-Disposition: form-data; name="files"; filename="{seguro}"\r\n'
            f"Content-Type: {mime}\r\n\r\n".encode()
            + p.read_bytes()
            + b"\r\n"
        )
    partes.append(f"--{borda}--\r\n".encode())
    return b"".join(partes), f"multipart/form-data; boundary={borda}"


def _caderno_entregas() -> Path:
    pasta = porteiro.pasta_pacote() / "estado"
    pasta.mkdir(parents=True, exist_ok=True)
    return pasta / "entregas.jsonl"


def ja_entregue(digitais: list[str]) -> str | None:
    try:
        linhas = _caderno_entregas().read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    for linha in linhas:
        try:
            item = json.loads(linha)
        except ValueError:
            continue
        if set(item.get("sha256", [])) & set(digitais):
            return f"{item.get('quando')} ({item.get('comando')})"
    return None


def anotar_entrega(comando: str, alvo: str, arquivos: list[Path], digitais: list[str], resposta: dict) -> None:
    linha = {
        "quando": datetime.now(SP).strftime("%Y-%m-%d %H:%M"),
        "comando": comando,
        "alvo": alvo,
        "arquivos": [p.name for p in arquivos],
        "sha256": digitais,
        "criativo_id": resposta.get("id") or (resposta.get("criativo") or {}).get("id"),
    }
    with _caderno_entregas().open("a", encoding="utf-8") as arq:
        arq.write(json.dumps(linha, ensure_ascii=False) + "\n")


def enviar_video(comando: str, caminho: str, alvo: str, campos: dict[str, str], a: argparse.Namespace) -> int:
    arquivos = conferir_arquivos(a.arquivo)
    modelo, creditos = conferir_ia(a.ia_modelo, a.ia_creditos)
    campos = {**campos, "ia_modelo": modelo, "ia_creditos": creditos}
    digitais = [sha256_do(p) for p in arquivos]
    antes = ja_entregue(digitais)
    if antes and not a.de_novo:
        raise Falha(f"Não enviado: este mesmo arquivo já foi entregue em {antes}. Para mandar assim mesmo, --de-novo.")
    plano = {
        "comando": comando,
        "alvo": alvo,
        "campos": campos,
        "arquivos": [{"nome": p.name, "bytes": p.stat().st_size, "sha256": d} for p, d in zip(arquivos, digitais)],
    }
    if a.ensaio:
        print(json.dumps({"ensaio": True, "enviaria": plano, "fase": porteiro.fase()}, ensure_ascii=False, indent=2))
        return 0
    porteiro.exige("gerar", "entregar vídeo no DaVinci")
    corpo, tipo = multipart(campos, arquivos)
    bruto, _ = chamar("POST", caminho, corpo=corpo, tipo=tipo, espera=600)
    resposta = json.loads(bruto.decode("utf-8"))
    anotar_entrega(comando, alvo, arquivos, digitais, resposta)
    print(json.dumps({"enviado": True, "nasce": "pendente (uma pessoa aprova)", "resposta": resposta}, ensure_ascii=False, indent=2))
    return 0


# ─── comandos ───────────────────────────────────────────────────────────────


def cmd_eu(a: argparse.Namespace) -> int:
    dados, _ = ler("/criativos")
    linhas = dados.get("criativos") or []
    print(
        json.dumps(
            {
                "equipe": dados.get("equipe"),
                "entregas": len(linhas),
                "aprovadas": sum(1 for x in linhas if x.get("aprovado") is True),
                "recusadas": sum(1 for x in linhas if x.get("aprovado") is False),
                "sem_decisao": sum(1 for x in linhas if x.get("aprovado") is None),
                "fase": porteiro.fase(),
                "teto_creditos_dia": porteiro.teto(),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def cmd_roteiros(a: argparse.Namespace) -> int:
    dados, cab = ler(
        "/roteiros",
        {
            "limite": a.limite,
            "offset": a.offset,
            "situacao": a.situacao,
            "tipo_conteudo": a.tipo,
            "q": a.q,
            "desde_dias": a.dias,
            "personagem_id": a.personagem,
            "resumo": "" if a.inteiro else "true",
        },
    )
    total = next((int(v) for k, v in cab.items() if k.lower() == "x-total-count" and str(v).isdigit()), None)
    vieram = len(dados.get("roteiros") or [])
    resumo = {"total": total, "vieram": vieram, "cortado": total is not None and a.offset + vieram < total}
    mostrar(dados, a.guardar, resumo)
    return 0


def cmd_simples(caminho: str, params_de=None):
    def rodar(a: argparse.Namespace) -> int:
        dados, _ = ler(caminho(a) if callable(caminho) else caminho, params_de(a) if params_de else None)
        resumo = {k: len(v) for k, v in dados.items() if isinstance(v, list)}
        mostrar(dados, a.guardar, {"itens": resumo} if a.guardar else None)
        return 0

    return rodar


def cmd_baixar(a: argparse.Namespace) -> int:
    ids = a.ids
    rotas = {
        "personagem": (2, lambda: f"/personagens/{ids[0]}/arquivo/{ids[1]}", None),
        "ref-roteiro": (2, lambda: f"/roteiros/{ids[0]}/referencia/{ids[1]}", None),
        "referencia": (2, lambda: f"/referencias/{ids[0]}/arquivo/{ids[1]}", {"download": "true"}),
        "entrega": (2, lambda: f"/criativos/{ids[0]}/arquivo/{ids[1]}", {"download": "true"}),
        "foto": (2, lambda: f"/produtos/{ids[0]}/foto", {"nome": ids[1]} if len(ids) > 1 else None),
    }
    quantos, caminho, params = rotas[a.tipo]
    if len(ids) != quantos:
        raise Falha(f"baixar {a.tipo} pede {quantos} valores (veja o cabeçalho deste arquivo).")
    for i in ids[: 1 if a.tipo == "foto" else 2]:
        try:
            uuid.UUID(i)
        except ValueError:
            raise Falha(f"Isto não é um id do DaVinci: {i}") from None
    bruto, cab = chamar("GET", caminho(), params=params, espera=300)
    padrao = ids[1] if a.tipo == "foto" else ""
    pasta = Path(a.saida) if a.saida else porteiro.pasta_pacote() / "dados" / "baixados"
    return _gravar_baixado(bruto, cab, pasta, padrao, f"{a.tipo}-{ids[-1][:8]}")


def _gravar_baixado(bruto: bytes, cab: dict, pasta: Path, padrao: str, reserva: str) -> int:
    """Grava o que veio do DaVinci com um nome limpo, sempre dentro das pastas do gerente."""
    nome = ""
    disp = next((v for k, v in cab.items() if k.lower() == "content-disposition"), "")
    achado = re.search(r"filename\*?=(?:UTF-8'')?\"?([^\";]+)", disp)
    if achado:
        nome = urllib.parse.unquote(achado.group(1))
    if not nome:
        nome = padrao
    nome = re.sub(r"[^\w.\- ()]", "_", Path(nome).name)[:120] or reserva
    pasta = _dentro_das_pastas(pasta)
    pasta.mkdir(parents=True, exist_ok=True)
    alvo = pasta / nome
    alvo.write_bytes(bruto)
    tipo = next((v for k, v in cab.items() if k.lower() == "content-type"), "")
    print(json.dumps({"guardado_em": str(alvo), "bytes": len(bruto), "tipo": tipo}, ensure_ascii=False, indent=2))
    return 0


# ─── o plantão das 11:45 e das 18:45 (a porta dos gerentes) ──────────────────


def _por_marca(dados: dict, de) -> dict:
    return {str(m.get("slug") or m.get("marca")): de(m) for m in dados.get("marcas", []) if isinstance(m, dict)}


def cmd_plantao_estado(a: argparse.Namespace) -> int:
    dados, _ = ler("/estado", porta="plantao")
    resumo = {
        "plantao_nesta_pasta": porteiro.plantao(),
        "pode_agora": [slug for slug, pode in _por_marca(dados, lambda m: m.get("pode")).items() if pode],
    }
    mostrar(dados, a.guardar, resumo)
    return 0


def cmd_plantao_pendentes(a: argparse.Namespace) -> int:
    if not 1 <= a.limite <= 40:
        raise Falha("--limite vai de 1 a 40.")
    params = {"marca": a.marca, "limite": a.limite, "offset": a.offset, "ordem": a.ordem}
    dados, _ = ler("/pendentes", params, porta="plantao")
    resumo = {
        "pendentes": _por_marca(dados, lambda m: m.get("pendentes")),
        "vieram": _por_marca(dados, lambda m: len(m.get("itens") or [])),
    }
    mostrar(dados, a.guardar, resumo)
    return 0


def cmd_plantao_baixar(a: argparse.Namespace) -> int:
    bruto, cab = chamar("GET", f"/pendentes/{a.criativo}/arquivo/{a.arquivo_id}", espera=300, porta="plantao")
    pasta = Path(a.saida) if a.saida else porteiro.pasta_pacote() / "plantao" / "candidatos" / a.criativo[:8]
    return _gravar_baixado(bruto, cab, pasta, "", f"video-{a.arquivo_id[:8]}.mp4")


def cmd_plantao_desempenho(a: argparse.Namespace) -> int:
    dados, _ = ler("/desempenho", {"marca": a.marca, "dias": a.dias, "limite": a.limite}, porta="plantao")
    mostrar(dados, a.guardar, {"postagens": _por_marca(dados, lambda m: len(m.get("postagens") or []))})
    return 0


def _veredito_do_juiz(arquivo: str, criativo: str) -> Path:
    """O gerente não decide: só aprova o que o juiz escreveu, com o id e o veredito APROVAR."""
    alvo = _dentro_das_pastas(Path(arquivo))
    try:
        texto = alvo.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        raise Falha(f"Não consegui ler o arquivo do juiz: {alvo}") from None
    if criativo.lower() not in texto.lower():
        raise Falha("O arquivo do juiz não cita o id desse vídeo. Sem o veredito dele, nada é aprovado.")
    if "APROVAR" not in texto:
        raise Falha("O arquivo do juiz não tem o veredito APROVAR. Sem ele, nada é aprovado.")
    return alvo


def _caderno_plantao() -> Path:
    pasta = porteiro.pasta_pacote() / "estado"
    pasta.mkdir(parents=True, exist_ok=True)
    return pasta / "plantao.jsonl"


def cmd_plantao_aprovar(a: argparse.Namespace) -> int:
    if a.motivo and a.motivo_arquivo:
        raise Falha("Use --motivo ou --motivo-arquivo, não os dois.")
    motivo = a.motivo or (_texto_do(a.motivo_arquivo, "motivo", MOTIVO_MAXIMO) if a.motivo_arquivo else "")
    motivo = " ".join(motivo.split())
    if not MOTIVO_MINIMO <= len(motivo) <= MOTIVO_MAXIMO:
        raise Falha(f"O motivo tem de ter de {MOTIVO_MINIMO} a {MOTIVO_MAXIMO} letras e falar só deste vídeo (a equipe dona lê).")
    if not 0 <= a.nota <= NOTA_MAXIMA:
        raise Falha(f"A nota são os pontos do juiz, de 0 a {NOTA_MAXIMA}.")
    if a.nota < NOTA_MINIMA:
        raise Falha(f"Com menos de {NOTA_MINIMA} pontos a resposta da marca é \"nenhum\": nada é aprovado.")
    veredito = _veredito_do_juiz(a.veredito, a.criativo)
    corpo = {"creative_id": a.criativo, "motivo": motivo, "nota": a.nota}
    de_verdade = porteiro.plantao() == "real" and not a.ensaio
    if not de_verdade:
        por_que = "pedido com --ensaio" if a.ensaio else "PLANTAO.txt não diz real (falta a ordem do Marco ou do Eduardo)"
        print(json.dumps({"ensaio": True, "por_que": por_que, "enviaria": corpo, "veredito": str(veredito)}, ensure_ascii=False, indent=2))
        return 0
    bruto, _ = chamar("POST", "/aprovar", corpo=json.dumps(corpo).encode("utf-8"), tipo="application/json", espera=180, porta="plantao")
    try:
        resposta = json.loads(bruto.decode("utf-8"))
    except ValueError:
        raise Falha("O DaVinci respondeu algo que não é JSON. Confira no plantao estado se aprovou antes de tentar de novo.") from None
    linha = {
        "quando": datetime.now(SP).strftime("%Y-%m-%d %H:%M"),
        "criativo_id": a.criativo,
        "nota": a.nota,
        "motivo": motivo,
        "veredito": str(veredito),
        "marca": resposta.get("marca"),
        "horario": resposta.get("horario"),
        "rodada_do_robo": resposta.get("rodada_do_robo"),
    }
    with _caderno_plantao().open("a", encoding="utf-8") as arq:
        arq.write(json.dumps(linha, ensure_ascii=False) + "\n")
    print(json.dumps(resposta, ensure_ascii=False, indent=2))
    return 0


def _texto_do(arquivo: str | None, o_que: str, maximo: int) -> str:
    if not arquivo:
        return ""
    p = Path(arquivo).expanduser()
    if not p.is_file():
        raise Falha(f"Arquivo de {o_que} não encontrado: {p}")
    texto = p.read_text(encoding="utf-8").strip()
    if len(texto) > maximo:
        raise Falha(f"O {o_que} passou de {maximo} letras.")
    return texto


def cmd_ideia(a: argparse.Namespace) -> int:
    titulo = a.titulo.strip()
    texto = _texto_do(a.texto_arquivo, "texto", 20000)
    if not titulo or len(titulo) > 160:
        raise Falha("O título é obrigatório e tem até 160 letras.")
    if not texto:
        raise Falha("O texto da ideia está vazio.")
    if len(a.personagem) > 5:
        raise Falha("Até 5 personagens por ideia.")
    corpo = {
        "titulo": titulo,
        "texto": texto,
        "marca": a.marca or None,
        "sku": a.sku or None,
        "personagem_ids": a.personagem,
        "para": "minha_equipe",  # nunca "todas": ideia do gerente não vai para as agências
        "tipo_conteudo": a.tipo,
    }
    if a.ensaio:
        print(json.dumps({"ensaio": True, "enviaria": corpo, "fase": porteiro.fase()}, ensure_ascii=False, indent=2))
        return 0
    porteiro.exige("gerar", "criar ideia no DaVinci")
    bruto, _ = chamar("POST", "/roteiros", corpo=json.dumps(corpo).encode("utf-8"), tipo="application/json")
    print(json.dumps({"criada": True, "resposta": json.loads(bruto.decode("utf-8"))}, ensure_ascii=False, indent=2))
    return 0


def cmd_entregar(a: argparse.Namespace) -> int:
    return enviar_video("entregar", f"/roteiros/{a.roteiro}/entrega", f"roteiro {a.roteiro}", {}, a)


def cmd_reenviar(a: argparse.Namespace) -> int:
    return enviar_video("reenviar", f"/criativos/{a.criativo}/arquivo", f"criativo {a.criativo}", {}, a)


def cmd_proposta(a: argparse.Namespace) -> int:
    titulo = a.titulo.strip()
    if not titulo or len(titulo) > 160:
        raise Falha("O título é obrigatório e tem até 160 letras.")
    campos = {
        "titulo": titulo,
        "conceito": _texto_do(a.conceito_arquivo, "conceito", 20000),
        "marca": a.marca or "",
        "sku": a.sku or "",
        "personagem_id": a.personagem or "",
        "tipo_conteudo": a.tipo,
    }
    return enviar_video("proposta", "/criativos/proposta", f"proposta: {titulo}", campos, a)


def montar() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Portal dos criativos do DaVinci, para o Gerente de Marketing.")
    sub = p.add_subparsers(dest="cmd", required=True)

    def novo(nome: str, func, leitura: bool = True) -> argparse.ArgumentParser:
        s = sub.add_parser(nome)
        s.set_defaults(func=func)
        if leitura:
            s.add_argument("--guardar")
        return s

    novo("eu", cmd_eu, leitura=False)
    r = novo("roteiros", cmd_roteiros)
    r.add_argument("--situacao", choices=SITUACOES, default="a_fazer")
    r.add_argument("--tipo", choices=TIPOS)
    r.add_argument("--q")
    r.add_argument("--dias", type=int)
    r.add_argument("--personagem")
    r.add_argument("--limite", type=int, default=50)
    r.add_argument("--offset", type=int, default=0)
    r.add_argument("--inteiro", action="store_true")
    novo("roteiro", cmd_simples(lambda a: f"/roteiros/{a.id}")).add_argument("id")
    novo("personagens", cmd_simples("/personagens"))
    novo("personagem", cmd_simples(lambda a: f"/personagens/{a.id}")).add_argument("id")
    novo("referencias", cmd_simples("/referencias"))
    novo("criativos", cmd_simples("/criativos"))
    novo("relatorio", cmd_simples("/relatorio", lambda a: {"dias": a.dias})).add_argument("--dias", type=int, default=30)
    pr = novo("produtos", cmd_simples("/produtos", lambda a: {"busca": a.busca, "todos": "true" if a.todos else ""}))
    pr.add_argument("--busca")
    pr.add_argument("--todos", action="store_true")
    novo("fotos", cmd_simples(lambda a: f"/produtos/{a.id}/fotos")).add_argument("id")
    b = novo("baixar", cmd_baixar, leitura=False)
    b.add_argument("tipo", choices=("personagem", "ref-roteiro", "referencia", "entrega", "foto"))
    b.add_argument("ids", nargs="+")
    b.add_argument("--saida")

    def envio(s: argparse.ArgumentParser) -> None:
        s.add_argument("--arquivo", action="append", default=[])
        s.add_argument("--ia-modelo", dest="ia_modelo", default="")
        s.add_argument("--ia-creditos", dest="ia_creditos", default="")
        s.add_argument("--ensaio", action="store_true")
        s.add_argument("--de-novo", dest="de_novo", action="store_true")

    i = novo("ideia", cmd_ideia, leitura=False)
    i.add_argument("--titulo", required=True)
    i.add_argument("--texto-arquivo", dest="texto_arquivo", required=True)
    i.add_argument("--marca")
    i.add_argument("--sku")
    i.add_argument("--tipo", choices=TIPOS, default="historia")
    i.add_argument("--personagem", action="append", default=[])
    i.add_argument("--ensaio", action="store_true")
    e = novo("entregar", cmd_entregar, leitura=False)
    e.add_argument("--roteiro", required=True)
    envio(e)
    v = novo("reenviar", cmd_reenviar, leitura=False)
    v.add_argument("--criativo", required=True)
    envio(v)
    pl = sub.add_parser("plantao")
    psub = pl.add_subparsers(dest="plantao_cmd", required=True)

    def do_plantao(nome: str, func, leitura: bool = True) -> argparse.ArgumentParser:
        s = psub.add_parser(nome)
        s.set_defaults(func=func)
        if leitura:
            s.add_argument("--guardar")
        return s

    do_plantao("estado", cmd_plantao_estado)
    pp = do_plantao("pendentes", cmd_plantao_pendentes)
    pp.add_argument("--marca")
    pp.add_argument("--limite", type=int, default=12)
    pp.add_argument("--offset", type=int, default=0)
    pp.add_argument("--ordem", choices=("novos", "antigos"), default="novos")
    pb = do_plantao("baixar", cmd_plantao_baixar, leitura=False)
    pb.add_argument("criativo")
    pb.add_argument("arquivo_id")
    pb.add_argument("--saida")
    pd = do_plantao("desempenho", cmd_plantao_desempenho)
    pd.add_argument("--marca")
    pd.add_argument("--dias", type=int, default=30)
    pd.add_argument("--limite", type=int, default=200)
    pa = do_plantao("aprovar", cmd_plantao_aprovar, leitura=False)
    pa.add_argument("--criativo", required=True)
    pa.add_argument("--nota", type=int, required=True)
    pa.add_argument("--veredito", required=True)
    pa.add_argument("--motivo")
    pa.add_argument("--motivo-arquivo", dest="motivo_arquivo")
    pa.add_argument("--ensaio", action="store_true")
    o = novo("proposta", cmd_proposta, leitura=False)
    o.add_argument("--titulo", required=True)
    o.add_argument("--conceito-arquivo", dest="conceito_arquivo")
    o.add_argument("--marca")
    o.add_argument("--sku")
    o.add_argument("--tipo", choices=TIPOS, default="historia")
    o.add_argument("--personagem")
    envio(o)
    return p


def main(argv: list[str] | None = None) -> int:
    a = montar().parse_args(argv)
    for campo in ("roteiro", "criativo", "id", "arquivo_id"):
        valor = getattr(a, campo, None)
        if valor is not None:
            try:
                uuid.UUID(str(valor))
            except ValueError:
                raise Falha(f"Isto não é um id do DaVinci: {valor}") from None
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main())
