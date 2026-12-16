"""Atendimento › painel do pedido, nota interna, foto e AdsPower (item 3, 01/10/2026).

Rotas novas da caixa `/atendimento`, separadas do `routers/atendimento.py`
(que já tem 3 mil linhas), com a MESMA trava de acesso (`_so_admin`: na
fase de observação toda a equipe lê e só ATENDIMENTO_USUARIOS mexe — a nota
e a foto são de quem mexe; o registro do AdsPower passa para quem lê) e o
mesmo escopo por equipe (`_conversa_ou_404`):

  GET  /api/atendimento/conversas/{id}/painel   estoque por item (lote comprado,
       lotes irmãos, kit), margem (a da aba Margem), Observações do Bling (GET
       ao vivo, 5 min de memória; `?atualizar=1` relê), links "Abrir no Bling"
       / "Abrir na plataforma", perfil do AdsPower e se a foto pode sair agora;
       e, com o pedido em 83955, o porquê (`ag_cancelamento`, item 4).
  GET  /api/atendimento/conversas/{id}/ficha    a ficha do pedido, a da tela Pedidos (M-882,
       14/12/2026, `ficha_pedido.py`): o ERP, o frete e as alterações; CPF, endereço e telefone
       mascarados no servidor para quem não tem Pedidos. Sem ficha, 200 com o motivo.
  POST /api/atendimento/conversas/{id}/ficha/comprador    "Alterar cliente e endereço" (M-883):
       só quem tem Pedidos; grava na leitura do comprador do ERP, nada vai à conta.
  POST /api/atendimento/conversas/{id}/notas    nota interna (só a equipe vê).
  GET  /api/atendimento/conversas/{id}/nf       a DANFE (PDF) da nota cheia do
       pedido (28/10/2026, `danfe.py`) — a tela anexa e manda pelo /foto.
  POST /api/atendimento/conversas/{id}/foto     UMA foto ou PDF ao comprador (multipart:
       `arquivo`, `legenda` no ML (obrigatória) e no Zap (opcional, 27/10/2026),
       `ultima_vista_id`, `confirmar`) — pelo caminho único de saída
       (`enviar.enviar_foto`): as mesmas travas e os mesmos códigos do POST
       /responder (409/422). Ou UM VÍDEO (19/11/2026, `video.py`), onde a
       plataforma aceita: conferido pelos bytes e convertido antes de sair.
  POST /api/atendimento/adspower/aberto         registra quem abriu qual perfil
       do AdsPower e quando (o DaVinci não fala com o AdsPower: quem abre é o
       navegador de quem clicou, na API local do computador dele).
  POST /api/atendimento/transcrever             o microfone da conversa (M-891,
       14/12/2026): o áudio (multipart `audio`, até 1 MB) vira texto pelo Whisper da
       Groq (`transcricao.py`). Não lê nem grava conversa; o áudio não é guardado.

Registro no `main.py`: `app.include_router(atendimento_painel_router.router)`
(o integrador encaixa; ver as pendências da frente C).
"""

from __future__ import annotations

import asyncio
import re
from typing import Annotated, Literal
from uuid import UUID

import structlog
from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import User
from app.routers.atendimento import (
    _contar_na_janela,
    _conversa_ou_404,
    _exigir_quem_responde_o_site,
    _mensagem_out,
    _nome,
    _quem_le,
    _recusa_http,
    _responde,
    _so_admin,
    _somente_leitura,
    _view,
)
from app.schemas.atendimento import ResponderOut
from app.schemas.atendimento_painel import (
    AdsPowerAbertoIn,
    AdsPowerAbertoOut,
    FichaCompradorIn,
    FichaCompradorOut,
    FichaOut,
    NotaIn,
    NotaOut,
    PainelOut,
    TranscricaoOut,
)
from app.services import erp_acesso
from app.services.atendimento import (
    danfe,
    enviar,
    ficha_pedido,
    foto,
    instagram,
    painel,
    sites_pessoa,
    transcricao,
    video,
)
from app.services.atendimento.constantes import (
    PLATAFORMA_SITE,
    PLATAFORMA_WHATSAPP,
    PLATAFORMAS_EXTERNAS,
)
from app.services.atendimento.enviar import EnvioRecusado
from app.services.atendimento.escopo import escopo_do_atendimento

logger = structlog.get_logger()

router = APIRouter(
    prefix="/api/atendimento", tags=["atendimento"], dependencies=[Depends(_so_admin)]
)


def _painel_do_instagram() -> PainelOut:
    """Direct do Instagram: não é loja de marketplace — sem pedido, sem perfil, sem foto."""
    return PainelOut(
        adspower={
            "motivo": "Direct do Instagram: não há perfil de loja no AdsPower.",
            "codigo": "sem_perfil",
        },
        envio_foto={
            "pode": False,
            "motivo": "Direct do Instagram é só leitura aqui.",
            "codigo": "somente_leitura",
        },
    )


async def _painel_do_zap(session: AsyncSession, conversa) -> PainelOut:
    """O Zap do número (19/10/2026): sem pedido no Bling nem perfil no AdsPower.

    A conversa é PRÉ-VENDA (sem venda vinculada até a Onda 6). A foto de
    saída (Onda 3, 27/10/2026, docs/zap/desenho.md §6.8): o botão segue as
    MESMAS travas do texto (`painel.situacao_da_foto` → `_destino_zap`) e a
    legenda é OPCIONAL, até 1.024 caracteres. Só leitura: nada a gravar.
    """
    envio_foto = await painel.situacao_da_foto(session, conversa)
    await session.rollback()
    return PainelOut(
        adspower={
            "motivo": "Zap (WhatsApp) sem venda vinculada: não há perfil de loja no AdsPower.",
            "codigo": "sem_perfil",
        },
        envio_foto=envio_foto,
    )


def _painel_externo(plataforma: str) -> PainelOut:
    """Carrinho do site e comentário das redes (02/10/2026): o cartão é outro.

    Não há pedido no Bling nem perfil de loja no AdsPower, e nada sai pela
    caixa (`enviar` recusa): o painel não procura nada disso. O Zap tem o
    seu (`_painel_do_zap`): ele responde pela caixa.
    """
    origem = "Carrinho do site" if plataforma == PLATAFORMA_SITE else "Comentário de rede social"
    return PainelOut(
        adspower={
            "motivo": f"{origem}: não há perfil de loja no AdsPower.",
            "codigo": "sem_perfil",
        },
        envio_foto={
            "pode": False,
            "motivo": f"{origem}: nada sai pela caixa do DaVinci.",
            "codigo": "somente_leitura",
        },
    )


@router.get("/conversas/{conversa_id}/painel", response_model=PainelOut)
async def painel_do_pedido(
    conversa_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(_view)],
    atualizar: Annotated[bool, Query()] = False,
) -> PainelOut:
    """O painel do pedido da conversa. Cada bloco falha sozinho; nunca 500 por um deles.

    `atualizar=1` relê as Observações no Bling na hora (pula a memória de 5 min).
    """
    if instagram.e_instagram(conversa_id):
        return _painel_do_instagram()
    scope = await escopo_do_atendimento(session, user)
    c = await _conversa_ou_404(session, conversa_id, scope)
    if c.plataforma == PLATAFORMA_WHATSAPP:
        return await _painel_do_zap(session, c)
    if c.plataforma == PLATAFORMA_SITE and foto.e_email_da_ponte(c):
        # O SAC do site responde pelo e-mail da ponte. O carrinho usa o painel externo.
        recusa = sites_pessoa.recusa_da_resposta(user, c)
        if recusa is not None:
            envio_foto = {"pode": False, "motivo": recusa, "codigo": enviar.RECUSA_SOMENTE_LEITURA}
        else:
            envio_foto = await painel.situacao_da_foto(session, c, escopo=scope)
        return PainelOut(
            adspower={
                "motivo": "E-mail do site: não há perfil de loja no AdsPower.",
                "codigo": "sem_perfil",
            },
            envio_foto=envio_foto,
        )
    if c.plataforma in PLATAFORMAS_EXTERNAS:
        return _painel_externo(c.plataforma)
    dados = await painel.painel_da_conversa(session, c, user=user, forcar_observacoes=atualizar)
    # Só leitura: nada a gravar (os blocos rodaram em SAVEPOINTs).
    await session.rollback()
    return PainelOut(**dados)


@router.get("/conversas/{conversa_id}/ficha", response_model=FichaOut)
async def ficha_do_pedido(
    conversa_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(_view)],
    atualizar: Annotated[bool, Query()] = False,
) -> FichaOut:
    """A ficha do pedido da conversa, a mesma da tela Pedidos (M-882). Sem ficha, 200 com o motivo.

    `atualizar=1` relê o ERP na hora (pula a memória de 60 s).
    """
    if instagram.e_instagram(conversa_id):
        return FichaOut(**ficha_pedido.sem_ficha(ficha_pedido.SEM_PEDIDO))
    scope = await escopo_do_atendimento(session, user)
    c = await _conversa_ou_404(session, conversa_id, scope)
    dados = await ficha_pedido.ficha_da_conversa(session, c, user=user, atualizar=atualizar)
    # Só leitura: nada a gravar.
    await session.rollback()
    return FichaOut(**dados)


@router.post("/conversas/{conversa_id}/ficha/comprador", response_model=FichaCompradorOut)
async def alterar_cliente_e_endereco(
    conversa_id: str,
    body: FichaCompradorIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(_view)],
) -> FichaCompradorOut:
    """O "Alterar cliente e endereço" da ficha (M-883), como o da tela Pedidos, com o e-mail de quem
    salvou. Responde a ficha relida e os campos que mudaram.

    Está em `ROTAS_DE_QUEM_RESPONDE` só para a trava da caixa deixar passar quem tem Pedidos e não
    mexe na caixa: quem decide é o `erp_acesso.liberado` daqui, a mesma régua do portão do ERP.
    """
    scope = await escopo_do_atendimento(session, user)
    c = await _conversa_ou_404(session, conversa_id, scope)
    if not erp_acesso.liberado(user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail={"code": "erp_sem_acesso"})
    try:
        dados = await ficha_pedido.alterar_comprador(
            session,
            c,
            user=user,
            buyer=body.buyer,
            recipient=body.recipient,
            numero=body.numero,
        )
    except ficha_pedido.CompradorRecusadoError as e:
        raise HTTPException(e.status, detail={"code": e.code, "message": e.message}) from e
    # No banco do DaVinci nada muda: quem guardou foi o ERP.
    await session.rollback()
    return FichaCompradorOut(**dados)


@router.post(
    "/conversas/{conversa_id}/notas", response_model=NotaOut, status_code=status.HTTP_201_CREATED
)
async def criar_nota(
    conversa_id: str,
    body: NotaIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(_responde)],
) -> NotaOut:
    """Nota interna: nunca é enviada, não conta como resposta, a IA não lê."""
    if instagram.e_instagram(conversa_id):
        raise _somente_leitura()
    scope = await escopo_do_atendimento(session, user)
    c = await _conversa_ou_404(session, conversa_id, scope)
    _exigir_quem_responde_o_site(user, c)
    try:
        m = await painel.criar_nota(session, c, body.texto, user_id=user.id)
    except painel.NotaInvalida as e:
        raise HTTPException(422, detail={"code": e.code, "detail": e.detail}) from e
    await session.commit()
    out = _mensagem_out(m, conversa=c, nomes={user.id: _nome(user)})
    # O `_mensagem_out` só põe nome de quem ENVIOU (davinci_humano): a nota
    # leva o nome de quem escreveu.
    out.autor_nome = _nome(user)
    return NotaOut(mensagem=out)


@router.post("/conversas/{conversa_id}/foto", response_model=ResponderOut)
async def enviar_foto(
    conversa_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(_responde)],
    arquivo: Annotated[list[UploadFile], File()],
    legenda: Annotated[str | None, Form(max_length=10_000)] = None,
    ultima_vista_id: Annotated[UUID | None, Form()] = None,
    confirmar: Annotated[bool, Form()] = False,
    para: Annotated[Literal["comprador", "mediador"] | None, Form()] = None,
    nf_chave: Annotated[str | None, Form(max_length=64)] = None,
    mail_message_id: Annotated[UUID | None, Form()] = None,
    confirmar_nao_responde: Annotated[bool, Form()] = False,
) -> ResponderOut:
    """Manda UMA foto ao comprador (Shopee, TikTok, pós-venda do ML e o Zap do número).

    E-mail da ponte (02/12/2026): PDF e foto vão no e-mail da resposta, com a
    `legenda` como texto; `mail_message_id` (qual e-mail responder) e
    `confirmar_nao_responde` como no /responder.

    Na reclamação do ML (28/10/2026), a foto/PDF vai na mensagem da reclamação,
    `para` o comprador ou o mediador (como o /responder).

    Várias (03/11/2026): o campo `arquivo` repetido — só onde vão NUMA
    mensagem (`foto.numa_mensagem`, o ML, até `foto.max_anexos`); nos chats a
    tela manda uma por vez, na ordem (cada uma é uma mensagem). Anexo que não
    serve → 422 com `anexo` = qual (1, 2…).

    Vídeo (19/11/2026): reconhecido pelos BYTES (MP4/MOV/3GP), sozinho no
    pedido; onde a plataforma não aceita vídeo → 422 com a frase de
    `video.motivo_sem_video`, ANTES de abrir o arquivo. Senão, sondado e
    convertido (`video.validar_para_a_caixa`, ffmpeg, em thread) antes da
    linha em voo — falhou aqui = nada saiu.

    Trava → 409 com o `code` (texto/foto reprovados → 422), como o
    /responder. Erro da PLATAFORMA não é erro HTTP: volta 200 com a mensagem
    em `falhou`/`revisar`. Com o envio desligado, recusa ANTES de olhar o
    arquivo — nada sobe para a plataforma.
    """
    if instagram.e_instagram(conversa_id):
        raise _somente_leitura()
    scope = await escopo_do_atendimento(session, user)
    c = await _conversa_ou_404(session, conversa_id, scope)
    if foto.e_email_da_ponte(c):
        # As travas do e-mail ESCOLHIDO (e o "enviar mesmo assim"), como no texto.
        from app.services.mail_atendimento import responder as mail_responder

        recusa = await mail_responder.motivo_sem_envio(
            session,
            c,
            mail_message_id=mail_message_id,
            confirmar_nao_responde=confirmar_nao_responde,
        )
    else:
        recusa = await enviar.motivo_para_nao_enviar(session, c, para=para)
    if recusa is not None:
        raise _recusa_http(recusa)
    motivo = foto.motivo_sem_foto(c)
    if motivo:
        raise _recusa_http(EnvioRecusado(enviar.RECUSA_FOTO_NAO_SUPORTADA, motivo))
    total = len(arquivo)
    if total > 1 and not foto.numa_mensagem(c):
        raise HTTPException(
            422,
            detail={
                "code": enviar.RECUSA_FOTO_INVALIDA,
                "detail": "Nesta plataforma cada foto vai numa mensagem: mande uma por vez.",
                "motivo": "uma_por_mensagem",
            },
        )
    if total > foto.max_anexos(c):
        raise HTTPException(
            422,
            detail={
                "code": enviar.RECUSA_FOTO_INVALIDA,
                "detail": f"Cabem até {foto.max_anexos(c)} anexos numa mensagem aqui.",
                "motivo": "anexos_demais",
            },
        )
    imagens: list[foto.Foto | video.Video] = []
    teto_leitura = max(foto.MAX_BYTES_UPLOAD, video.MAX_BYTES_UPLOAD_VIDEO) + 1
    for i, arq in enumerate(arquivo, 1):
        dados = await arq.read(teto_leitura)
        if video.eh_video(dados):
            imagens.append(await _video_da_rota(c, arq, dados, i=i, total=total))
            continue
        try:
            # A conferência e, no PDF (a NF), a conversão: o PDF só fica PDF onde a
            # plataforma aceita arquivo (pós-venda do ML); nos chats sem arquivo vira
            # imagem. PyMuPDF é síncrono: fora do laço de eventos.
            imagens.append(
                await asyncio.to_thread(
                    foto.validar_para_a_caixa, c, dados, arq.filename, arq.content_type
                )
            )
        except foto.FotoInvalida as e:
            detalhe = e.detail if total == 1 else f"{arq.filename or f'Anexo {i}'}: {e.detail}"
            raise HTTPException(
                422,
                detail={
                    "code": enviar.RECUSA_FOTO_INVALIDA,
                    "detail": detalhe,
                    "motivo": e.code,
                    **({"anexo": i} if total > 1 else {}),
                },
            ) from e
    try:
        m = await enviar.enviar_foto(
            session,
            c,
            imagens[0] if total == 1 else imagens,
            legenda=legenda,
            user=user,
            ultima_vista_id=ultima_vista_id,
            confirmar=confirmar,
            para=para,
            # Só a chave de 44 dígitos (o anexo do botão "NF"); o resto é ignorado.
            nf_chave=nf_chave if nf_chave and re.fullmatch(r"\d{44}", nf_chave) else None,
            mail_message_id=mail_message_id,
            confirmar_nao_responde=confirmar_nao_responde,
        )
    except EnvioRecusado as e:
        logger.info(
            "atendimento_foto_recusada", conversa_id=str(c.id), code=e.code, user_id=str(user.id)
        )
        raise _recusa_http(e) from e
    return ResponderOut(mensagem=_mensagem_out(m, conversa=c, nomes={user.id: _nome(user)}))


async def _video_da_rota(c, arq: UploadFile, dados: bytes, *, i: int, total: int) -> video.Video:
    """O vídeo do POST /foto, pronto para sair (ou 422 com a frase da tela)."""

    def _recusa(code: str, detalhe: str) -> HTTPException:
        return HTTPException(
            422,
            detail={
                "code": enviar.RECUSA_FOTO_INVALIDA,
                "detail": detalhe if total == 1 else f"{arq.filename or f'Anexo {i}'}: {detalhe}",
                "motivo": code,
                **({"anexo": i} if total > 1 else {}),
            },
        )

    motivo = video.motivo_sem_video(c)
    if motivo:
        raise _recusa("video_nao_suportado", motivo)
    if total > 1:
        raise _recusa("video_sozinho", "O vídeo vai sozinho numa mensagem: mande um de cada vez.")
    try:
        return await asyncio.to_thread(
            video.validar_para_a_caixa, c, dados, arq.filename, arq.content_type
        )
    except foto.FotoInvalida as e:
        raise _recusa(e.code, e.detail) from e


@router.get("/conversas/{conversa_id}/nf")
async def nf_do_pedido(
    conversa_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(_responde)],
) -> Response:
    """A DANFE (PDF) da nota CHEIA do pedido da conversa — o atalho "Anexar a NF".

    Desenhada do XML autorizado (`danfe.py`); a tela anexa o arquivo e a
    pessoa manda pelo POST /foto (o caminho único de saída). Só de quem
    responde. Sem NF cheia autorizada → 404 com `code` e a frase da tela.

    Na conversa do caso do SAC (M-906), a NF da venda ligada ao caso, só no CPF do formulário.
    """
    if instagram.e_instagram(conversa_id):
        raise _somente_leitura()
    scope = await escopo_do_atendimento(session, user)
    c = await _conversa_ou_404(session, conversa_id, scope)
    _exigir_quem_responde_o_site(user, c)
    try:
        nf = await danfe.nf_para_anexar(session, c, escopo=scope)
        pdf = await danfe.pdf_da_nf(session, nf)
    except danfe.NfIndisponivel as e:
        raise HTTPException(404, detail={"code": e.code, "detail": e.detail}) from e
    logger.info("atendimento_nf_gerada", conversa_id=str(c.id), nf_id=nf.id, bytes=len(pdf))
    return Response(
        content=pdf,
        media_type=foto.PDF,
        headers={
            "Content-Disposition": f'inline; filename="{nf.nome_arquivo}"',
            "X-NF-Numero": nf.numero,
            # A tela devolve no POST /foto: a NF mandada pela pessoa fica marcada
            # e o agente nunca a repete (`nf_automatica.ja_enviada`).
            "X-NF-Chave": nf.chave,
            "Cache-Control": "no-store",
        },
    )


@router.post("/adspower/aberto", response_model=AdsPowerAbertoOut)
async def adspower_aberto(
    body: AdsPowerAbertoIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(_quem_le)],
) -> AdsPowerAbertoOut:
    """Registra quem abriu (ou tentou abrir) qual perfil do AdsPower, e quando.

    Na fase de observação quem só lê também registra (`ROTAS_DE_QUEM_LE`): o
    "Abrir na plataforma" abre o perfil no computador dela, e o log não pode
    falhar calado.

    O perfil é RELIDO aqui pela conversa (não vem da tela): o registro diz
    o perfil de verdade daquela loja. Só ids e códigos no registro. Exige a
    mesma permissão do cadastro de Lojas (`painel.ve_lojas`) que o painel
    pede para mostrar o perfil.
    """
    if not painel.ve_lojas(user):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            detail={"code": "forbidden", "resource": "lojas_info", "action": "view"},
        )
    # O id ANTES do rollback abaixo: o `user` foi lido na MESMA sessão (o
    # `get_current_user` usa a do pedido) e o rollback expira tudo — ler
    # `user.id` depois disso é ida ao banco fora do greenlet (MissingGreenlet
    # → 500 em todo clique; produção, 04/10/2026).
    user_id = str(user.id)
    perfil = None
    store_info_id = None
    conversa_id = None
    if body.conversa_id is not None:
        scope = await escopo_do_atendimento(session, user)
        c = await _conversa_ou_404(session, str(body.conversa_id), scope)
        conversa_id = str(c.id)
        dados = await painel.perfil_adspower(session, c)
        perfil = dados.get("perfil")
        store_info_id = dados.get("store_info_id")
    await session.rollback()
    logger.info(
        "atendimento_adspower_aberto",
        user_id=user_id,
        conversa_id=conversa_id,
        store_info_id=store_info_id,
        perfil=perfil,
        resultado=body.resultado,
        codigo=body.codigo,
    )
    return AdsPowerAbertoOut(registrado=True, perfil=perfil)


@router.post("/transcrever", response_model=TranscricaoOut)
async def transcrever_audio(
    user: Annotated[User, Depends(_responde)],
    audio: Annotated[UploadFile, File()],
) -> TranscricaoOut:
    """O áudio do microfone da conversa vira texto (M-891, 14/12/2026).

    Para quem responde; a tela põe o texto na caixa de resposta, onde está o
    cursor — nada sai daqui para o comprador. Recusas `{code, detail}`: 409
    `transcricao_desligada`, 422 `audio_grande`/`audio_invalido`/`audio_sem_fala`,
    429 `transcricao_limite` e 502 `transcricao_falhou`. O áudio e o texto não vão
    para o log.
    """
    try:
        if not transcricao.disponivel():
            raise transcricao.TranscricaoRecusada(transcricao.TRANSCRICAO_DESLIGADA)
        # Um byte a mais que o teto basta para recusar o grande sem ler o resto.
        dados = await audio.read(transcricao.MAX_BYTES_AUDIO + 1)
        transcricao.conferir(dados)
        # Só o que vai mesmo à Groq conta no teto da pessoa.
        try:
            quantas = await _contar_na_janela(f"atd:transcrever:pessoa:{user.id}")
        except Exception as e:  # noqa: BLE001
            # Sem o contador não há como segurar a rajada (cada áudio é pago): melhor não ir.
            logger.warning("atendimento_transcricao_contador_falhou", err=type(e).__name__)
            raise transcricao.TranscricaoRecusada(transcricao.TRANSCRICAO_FALHOU) from e
        if quantas > transcricao.LIMITE_POR_MINUTO:
            raise transcricao.TranscricaoRecusada(transcricao.TRANSCRICAO_LIMITE)
        return TranscricaoOut(texto=await transcricao.transcrever(dados))
    except transcricao.TranscricaoRecusada as e:
        raise HTTPException(e.status, detail={"code": e.code, "detail": e.detail}) from e
