"""Quem VÊ e quem MEXE na caixa /atendimento (fase de observação).

30/09/2026 (Eduardo): a caixa nasceu só para os admins de
`ATENDIMENTO_USUARIOS` (hoje thorfinn e heisenberg; vazio = todo admin).

07/10/2026 (Eduardo: "pode liberar pras outras pessoas do DaVinci verem pra
já obtermos feedbacks, mas claro por enquanto só leitura ... continua só
sugerindo ali se clicar"): a MESMA lista passou a dizer quem MEXE
(`pode_mexer`: responder, fechar, atribuir, pausar a IA, etiqueta, nota,
foto, Lojas e modo, Automáticas, manual, respostas prontas...). Todo o resto
da equipe ativa LÊ (`pode_ver`) — a fila, a conversa, as abas, o painel, as
métricas, as abas de configuração só para ver — e pode pedir a sugestão da
IA e dar 👍/👎 nela (o feedback que o dono quer; nada disso sai para a
plataforma). O que passa para quem só lê está no router
(`routers/atendimento.py`, `ROTAS_DE_QUEM_LE`).

A trava do router e o `/api/auth/me` (chaves `atendimento` = vê e
`atendimento_mexe` = mexe, que o menu e a página leem) usam estas mesmas
funções: menu, página e API nunca discordam. Por cima vale o escopo por
PESSOA (30/10/2026, `services/atendimento/escopo.py`): quem não é admin vê só
as lojas dele (`atendimento_lojas_pessoa`) — sem loja, nenhuma.
"""

from app.config import get_settings
from app.models import User, UserRole, UserStatus
from app.services.mail_atendimento import constantes as mail_constantes


def usuarios_liberados() -> frozenset[str]:
    bruto = get_settings().atendimento_usuarios or ""
    return frozenset(e.strip().lower() for e in bruto.split(",") if e.strip())


def pode_mexer(user: User) -> bool:
    """Mexe em tudo: admin com o e-mail em ATENDIMENTO_USUARIOS (vazio = todo admin)."""
    if user.role != UserRole.ADMIN:
        return False
    lista = usuarios_liberados()
    return not lista or (user.email or "").strip().lower() in lista


# Nome de 30/09/2026, quando a lista dizia quem VIA a caixa. Hoje é quem mexe.
liberado = pode_mexer


# Permissões que não tiram a pessoa do "operador puro". `estoque_produtos` (05/12/2026) é mais uma
# aba do Estoque. As mesmas do web: middleware/auth.global.ts e components/AppSidebar.vue.
SO_DE_ESTOQUE = frozenset({"controle_estoque", "estoque_produtos"})


def operador_de_estoque(user: User) -> bool:
    """O "operador puro" que o web prende no /controle-estoque.

    A mesma conta do `middleware/auth.global.ts` e do `isOperator` do
    AppSidebar: não-admin, com etiqueta de estoque e sem NENHUMA permissão fora
    do estoque (`SO_DE_ESTOQUE`). Para ele a tela do atendimento nem existe; a API não
    abre o que o menu não mostra.
    """
    if user.role == UserRole.ADMIN or not (user.stock_tags or []):
        return False
    for recurso, perm in (user.permissions or {}).items():
        if recurso in SO_DE_ESTOQUE or not isinstance(perm, dict):
            continue
        if perm.get("view") or perm.get("edit") or perm.get("delete"):
            return False
    return True


def pode_ver(user: User) -> bool:
    """Lê a caixa: toda pessoa ATIVA do DaVinci, admin ou não (menos o operador
    de estoque). O escopo por equipe decide QUAIS lojas ela vê."""
    if user.status != UserStatus.ACTIVE:
        return False
    return pode_mexer(user) or not operador_de_estoque(user)


def pode_responder(user: User) -> bool:
    """Responde e cuida das conversas: toda pessoa que vê a caixa.

    28/10/2026, o Eduardo, ao trocar o Duoke pelo DaVinci: "ative resposta pra
    todos — a IA só sugere por enquanto, mas a pessoa já pode responder em
    todos". Vale para as ações DA CONVERSA (`routers/atendimento.py`,
    `ROTAS_DE_QUEM_RESPONDE`: responder, foto, nota, etiqueta, fechar, marcar
    lida...). Configurar a caixa (modo das lojas, manual, automáticas,
    respostas prontas, Zap, zerar não lidas) continua de `pode_mexer`.

    03/11/2026, o Eduardo: "quero que funcione para quem também usa o
    atendimento, não só admin, essa parte de troca, que é as 3 equipes que vão
    gerenciar" — a troca de produto e a oferta (`troca.pode_escrever`) também
    são de quem responde, nas lojas dela.
    """
    return pode_ver(user)


def so_le(user: User) -> bool:
    """Vê, mas não mexe: a tela esconde as ações e a API recusa a escrita (403)."""
    return pode_ver(user) and not pode_mexer(user)


def _leitura_email_concedida(user: User, recurso: str) -> bool:
    grant = (user.permissions or {}).get(recurso)
    return (
        user.status == UserStatus.ACTIVE
        and isinstance(grant, dict)
        and grant.get("view") is True
    )


def ve_caixa_email(user: User) -> bool:
    """A caixa completa: admin ou leitura explícita, ainda limitada por caixa.

    A permissão da aba/Filas sozinha não abre mensagens da Central. Operações
    exigem concessão própria; configurar e administrar continuam de admin.
    """
    return user.role == UserRole.ADMIN or _leitura_email_concedida(
        user, "atendimento_email_leitura"
    ) or _leitura_email_concedida(user, "atendimento_email_operacao")


def ve_aba_email(user: User) -> bool:
    """Admin ou concessões novas de leitura da aba ou da caixa (04/11/2026).

    `atendimento_email_aba` mantém acesso às Filas. `atendimento_email_leitura`
    também abre a aba para consultar as caixas autorizadas. Nenhuma delas
    permite enviar/configurar nem amplia o escopo das lojas. A permissão
    antiga `atendimento_email` continua sem abrir a aba.
    """
    return ve_caixa_email(user) or _leitura_email_concedida(user, "atendimento_email_aba")


def so_le_filas_email(user: User) -> bool:
    """Quem VÊ as filas da aba E-mail sem mexer: não é admin e tem
    `atendimento_email_aba` view (04/11/2026, o Eduardo, do marrocos: "dxa ele ver
    tdo na aba de email dele la as lojas sege so as dele"). As rotas recortam pelas
    lojas dele (`routers/atendimento_email.py`, `_email_nas_lojas`). A leitura da
    caixa (`atendimento_email_leitura`) e a permissão antiga não entram aqui."""
    return user.role != UserRole.ADMIN and _leitura_email_concedida(user, "atendimento_email_aba")


def le_filas_email(user: User) -> bool:
    """As LEITURAS das filas, das pastas e das regras: quem mexe ou `so_le_filas_email`."""
    return pode_mexer(user) or so_le_filas_email(user)


def opera_caixa_email(user: User, *, excluir: bool = False) -> bool:
    """Operação explícita das caixas já autorizadas, sem conceder administração."""
    if user.status != UserStatus.ACTIVE:
        return False
    if user.role == UserRole.ADMIN:
        return True
    grant = (user.permissions or {}).get("atendimento_email_operacao")
    return (
        isinstance(grant, dict)
        and grant.get("view") is True
        and grant.get("edit") is True
        and (not excluir or grant.get("delete") is True)
    )


def responde_email(user: User) -> bool:
    """A concessão nova habilita envio sem reativar permissões antigas."""
    return user.role != UserRole.ADMIN and opera_caixa_email(user)


# ── Atendimento › Sites para quem não é admin (01/12/2026) ────────────────
#
# O dono, 01/12/2026: o "cairo sa" (não admin) precisa ver no Atendimento a
# área Sites — o CHAT do carrinho dos sites e os e-mails/chamados dos 4 sites
# (Charlots, Uranyx, 7buyers, Makisa) nas caixas SAC e Laudo — e RESPONDER o
# SAC/Laudo. A caixa ADMIN do site NUNCA (tem e-mail interno: renovação, avisos
# de API). As chaves são as da barra (`mail_atendimento.constantes`: a caixa de
# cada e-mail sai de `barra_lojas.caixa_do_site` — sac@ = SAC, o tipo laudo =
# Laudo, o resto = Admin; o chamado entra só com TODO e-mail recebido nestas
# caixas, `sites_pessoa`). O chat do carrinho continua sem resposta para todos
# (decisão de produto, `enviar.py`).
CAIXAS_DOS_SITES_FORA_DO_ADMIN: frozenset[str] = frozenset(
    {mail_constantes.CAIXA_DO_SITE_SAC, mail_constantes.CAIXA_DO_SITE_LAUDO}
)


def _concessao(user: User, recurso: str) -> dict:
    grant = (user.permissions or {}).get(recurso)
    return grant if isinstance(grant, dict) else {}


def ve_sites(user: User) -> bool:
    """Vê a área Sites (o chat do carrinho e o SAC/Laudo dos sites): admin, ou a
    permissão `atendimento_sites` view — sempre com o usuário ATIVO."""
    if user.status != UserStatus.ACTIVE:
        return False
    return user.role == UserRole.ADMIN or _concessao(user, "atendimento_sites").get("view") is True


def responde_sites(user: User) -> bool:
    """Responde o SAC/Laudo dos sites: admin, ou `atendimento_sites` view + edit (ativo).
    Só ver não responde; a caixa Admin do site continua fora para quem não é admin."""
    if user.status != UserStatus.ACTIVE:
        return False
    if user.role == UserRole.ADMIN:
        return True
    grant = _concessao(user, "atendimento_sites")
    return grant.get("view") is True and grant.get("edit") is True
