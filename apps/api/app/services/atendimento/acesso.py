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

16/12/2026 (M-959): quem VÊ passou a ser do cadastro de grupos, por subaba: a Caixa
(`ve_caixa`), as Métricas (`ve_metricas`) e a Garantia (`ve_garantia`). Administrador e o dono
(`owner_open_id`) veem sempre; o operador de estoque, nunca. `pode_ver` = vê alguma das três.

A trava do router e o `/api/auth/me` (chaves `atendimento` = vê e
`atendimento_mexe` = mexe, que o menu e a página leem; e `atendimento_abas`, as
subabas da pessoa) usam estas mesmas funções: menu, página e API nunca
discordam. Por cima vale o escopo por EQUIPE (M-962, 15/12/2026,
`services/atendimento/escopo.py`): quem não é admin vê só as contas das Equipes
dele — sem equipe, nenhuma.
"""

from app.config import get_settings
from app.models import User, UserRole, UserStatus
from app.services.mail_atendimento import constantes as mail_constantes
from app.services.sku_tags import tags_da_pessoa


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
# aba do Estoque. `estoque_gerente` (Eduardo 12/12/2026) também: a caixinha que dá a aba Gerente do
# Estoque a quem já é do estoque não abre o Atendimento. `tabela_precos_tarefas` (M-823,
# 13/12/2026): saiu do cadastro de grupos e não abre mais nada (o Gerente é só do administrador);
# gravada e escondida, não pode abrir o Atendimento. As mesmas do web: middleware/auth.global.ts
# e components/AppSidebar.vue.
SO_DE_ESTOQUE = frozenset(
    {
        "controle_estoque",
        "estoque_produtos",
        "estoque_gerente",
        "tabela_precos_tarefas",
        # M-959 e M-962: as subabas do Atendimento pelo grupo não fazem do operador um supervisor.
        "atendimento_caixa",
        "atendimento_metricas",
        "atendimento_redes",
        "atendimento_zap",
    }
)


def operador_de_estoque(user: User) -> bool:
    """O "operador puro" que o web prende no /controle-estoque.

    A mesma conta do `middleware/auth.global.ts` e do `isOperator` do
    AppSidebar: não-admin, com etiqueta de estoque e sem NENHUMA permissão fora
    do estoque (`SO_DE_ESTOQUE`). Para ele a tela do atendimento nem existe; a API não
    abre o que o menu não mostra.
    """
    if user.role == UserRole.ADMIN or not tags_da_pessoa(user.stock_tags):
        return False
    for recurso, perm in (user.permissions or {}).items():
        if recurso in SO_DE_ESTOQUE or not isinstance(perm, dict):
            continue
        if perm.get("view") or perm.get("edit") or perm.get("delete"):
            return False
    return True


def _concessao(user: User, recurso: str) -> dict:
    grant = (user.permissions or {}).get(recurso)
    return grant if isinstance(grant, dict) else {}


def e_o_dono(user: User) -> bool:
    """O dono do sistema, pelo `owner_open_id` (como em celulares/acesso.py). Aqui ele não precisa
    ser administrador: vê o Atendimento sem estar em grupo nenhum."""
    dono = get_settings().owner_open_id
    return bool(dono) and getattr(user, "open_id", None) == dono


def _ve_a_subaba(user: User, *recursos: str) -> bool:
    """M-959 (16/12/2026): a subaba abre para o administrador, para o dono e para quem tem o Ver de
    uma destas chaves nos grupos, sempre com o usuário ATIVO. O operador de estoque fica de fora
    mesmo com a caixinha marcada."""
    if user.status != UserStatus.ACTIVE:
        return False
    if user.role == UserRole.ADMIN or e_o_dono(user):
        return True
    if operador_de_estoque(user):
        return False
    return any(_concessao(user, r).get("view") is True for r in recursos)


def ve_caixa(user: User) -> bool:
    """Atendimento › Caixa (`atendimento_caixa` Ver): a fila, as conversas e tudo o que é delas."""
    return _ve_a_subaba(user, "atendimento_caixa")


def ve_metricas(user: User) -> bool:
    """Atendimento › Métricas (`atendimento_metricas` Ver)."""
    return _ve_a_subaba(user, "atendimento_metricas")


def ve_garantia(user: User) -> bool:
    """Atendimento › Garantia: quem tem `garantias` Ver e, como sempre foi, quem vê a Caixa (a aba
    nasceu "para quem já pode ver o Atendimento" e ninguém pode perder a tela)."""
    return _ve_a_subaba(user, "garantias", "atendimento_caixa")


def abas(user: User) -> list[str]:
    """As subabas do Atendimento que a pessoa abre, para a tela (o /me, `atendimento_abas`). E-mail
    e Gerente são só do administrador e têm a régua deles."""
    regras = (("caixa", ve_caixa), ("garantia", ve_garantia), ("metricas", ve_metricas))
    return [nome for nome, ve in regras if ve(user)]


def pode_ver(user: User) -> bool:
    """Entra no Atendimento (o item do menu e a página): vê ao menos uma das subabas (M-959). O
    escopo por equipe decide QUAIS lojas ela vê."""
    return bool(abas(user))


def pode_responder(user: User) -> bool:
    """Responde e cuida das conversas: toda pessoa que vê a Caixa.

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
    return ve_caixa(user)


def so_le(user: User) -> bool:
    """Vê, mas não mexe: a tela esconde as ações e a API recusa a escrita (403)."""
    return pode_ver(user) and not pode_mexer(user)


# M-732/M-733 (Harry 10/12/2026, Prévia 139): "A caixa de e-mail só pode ser acessada por
# usuário do tipo administrador" — administrador = perfil Administrador no cadastro de usuários.
# As concessões `atendimento_email_aba`, `atendimento_email_leitura` e
# `atendimento_email_operacao` não abrem mais nada da aba E-mail nem de /api/mail (ficam
# guardadas no usuário, sem efeito). A Caixa do Atendimento não muda: as rotas dela (conversas,
# barra das lojas, e-mails da loja) seguem `pode_ver` + escopo.
def ve_caixa_email(user: User) -> bool:
    """A caixa completa (a Central, /api/mail): só administrador (M-732)."""
    return user.role == UserRole.ADMIN


def ve_aba_email(user: User) -> bool:
    """A aba E-mail e as rotas que só ela usa: só administrador (M-732)."""
    return user.role == UserRole.ADMIN


def so_le_filas_email(user: User) -> bool:
    """Quem só VIA as Filas da aba (`atendimento_email_aba`, 04/11/2026). As Filas saíram
    (M-733) e a aba é só de administrador: ninguém mais cai aqui. A função fica para as rotas
    que ainda a consultam."""
    return False


def le_filas_email(user: User) -> bool:
    """As LEITURAS das filas, das pastas e das regras: quem mexe (sempre administrador, M-733)."""
    return pode_mexer(user)


def opera_caixa_email(user: User, *, excluir: bool = False) -> bool:
    """Operar as caixas (responder, compor, excluir): só administrador ativo (M-732)."""
    return user.status == UserStatus.ACTIVE and user.role == UserRole.ADMIN


def responde_email(user: User) -> bool:
    """Quem não é admin e operava a caixa (a concessão de operação). Desde a M-732, ninguém."""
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


def _ve_na_caixa(user: User, recurso: str) -> bool:
    """Ver numa caixinha de dentro da Caixa (Sites, Redes sociais, Zap): admin, ou Ver nela E na
    Caixa (M-962: sem a Caixa, `ve_caixa`, nenhuma das três abre nada) — sempre com o usuário ATIVO."""
    if not ve_caixa(user):
        return False
    return user.role == UserRole.ADMIN or _concessao(user, recurso).get("view") is True


def ve_sites(user: User) -> bool:
    """Vê a área Sites (o chat do carrinho e o SAC/Laudo dos sites): admin, ou a
    permissão `atendimento_sites` view."""
    return _ve_na_caixa(user, "atendimento_sites")


def _responde_na_caixa(user: User, recurso: str) -> bool:
    return _ve_na_caixa(user, recurso) and (
        user.role == UserRole.ADMIN or _concessao(user, recurso).get("edit") is True
    )


def responde_sites(user: User) -> bool:
    """Responde o SAC/Laudo dos sites: admin, ou `atendimento_sites` view + edit (ativo).
    Só ver não responde; a caixa Admin do site continua fora para quem não é admin."""
    return _responde_na_caixa(user, "atendimento_sites")


# ── Atendimento › Redes sociais e Zap pelo grupo (M-962, 15/12/2026) ─────


def ve_redes(user: User) -> bool:
    """Vê o Direct e os comentários das redes: admin, ou `atendimento_redes` Ver. Responder um
    comentário continua só de quem mexe na caixa (`pode_mexer`)."""
    return _ve_na_caixa(user, "atendimento_redes")


def ve_zap(user: User) -> bool:
    """Vê o Zap dos números das contas dele (`escopo`): admin, ou `atendimento_zap` Ver."""
    return _ve_na_caixa(user, "atendimento_zap")


def responde_zap(user: User) -> bool:
    """Responde o Zap dos números das contas dele: admin, ou `atendimento_zap` Ver e Editar."""
    return _responde_na_caixa(user, "atendimento_zap")
