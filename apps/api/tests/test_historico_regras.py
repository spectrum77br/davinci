"""Regras do Histórico que precisam continuar valendo quando o sistema mudar.

- a máscara de segredo do banco (SQL) e a do servidor (Python) concordam;
- as ações e revelações listadas em nomes.py existem de verdade;
- toda tabela de negócio tem o gatilho, e as do próprio Histórico não.
"""

import pytest
from sqlalchemy import text

from app.historico import nomes
from app.historico import sql as hsql
from app.historico.mascara import e_segredo, limpar_texto
from app.main import app
from app.models.base import Base

SEGREDOS = [
    "password", "password_hash", "password_enc", "senha", "senha_enc", "sac_senha_enc",
    "code_hash", "session_nonce", "credentials", "code_verifier", "basic_auth_b64",
    "authorization_code", "access_token", "refresh_token", "token_enc", "token_hash",
    "juridico_token", "proxy_password", "proxy_user", "blob", "client_secret", "api_key",
    "partner_key", "app_secret", "lwa_client_secret", "planilha_b64", "turnstile_token",
    "secret_hint",
]
NAO_SEGREDOS = [
    "token_expires_at", "has_senha", "senha_status", "senha_enviada_at", "senha_erro",
    "senha_origem", "senha_extra", "ultima_passada", "certificado", "chave", "chave_acesso",
    "cartao", "assinatura", "dedupe_key", "push_key", "name", "sku", "price_override",
    "commission", "observation", "email", "cnpj", "ip", "bling_login", "last_login_at",
    "token_conta_externa", "status",
]
TEXTOS = [
    ("senha do aparelho: 4821", "senha do aparelho: ***"),
    ("a senha é 4821, entregar amanhã", "a senha é ***, entregar amanhã"),
    ("Senha extra liberada", "Senha extra liberada"),
    ("senha do cliente não informada, pedido 2939", "senha do cliente não informada, pedido 2939"),
    ("Authorization: Bearer abcdefgh12345678", "Authorization: Bearer ***"),
    ("https://x.com/cb?code=AbC123&state=zz", "https://x.com/cb?code=***&state=***"),
    ("proxy socks5://joao:s3nh4@1.2.3.4", "proxy socks5://***:***@1.2.3.4"),
    ("token APP_USR-1234567890-abcdef", "token APP_USR-***"),
    ("pedido 293114 enviado", "pedido 293114 enviado"),
    ("login x senha: Abacaxi!", "login x senha: ***"),
    ("Password: Loja2024!", "Password: ***"),
    ('config {"api_key": "abc123", "x": 1}', 'config {"api_key": "***", "x": 1}'),
    ("Authorization: Basic dXNlcjpwYXNz", "Authorization: Basic ***"),
    ("Camiseta Basic Feminina", "Camiseta Basic Feminina"),
    ("Senha extra: liberada", "Senha extra: liberada"),
    ("pin: 1234", "pin: ***"),
]


def test_regra_de_segredo_python():
    assert [n for n in SEGREDOS if not e_segredo(n)] == []
    assert [n for n in NAO_SEGREDOS if e_segredo(n)] == []


@pytest.mark.asyncio
async def test_banco_e_servidor_concordam(db):
    for nome in SEGREDOS + NAO_SEGREDOS:
        r = (await db.execute(text("SELECT historico_e_segredo(:n)"), {"n": nome})).scalar_one()
        assert r is e_segredo(nome), nome
    for entrada, esperado in TEXTOS:
        assert limpar_texto(entrada) == esperado, entrada
        r = (await db.execute(text("SELECT historico_limpa_texto(:t)"), {"t": entrada})).scalar_one()
        assert r == esperado, entrada


def _rotas() -> set[tuple[str, str]]:
    saida = set()
    for r in app.routes:
        for m in getattr(r, "methods", None) or ():
            saida.add((m, getattr(r, "path", "")))
    return saida


def test_acoes_listadas_existem():
    """Rota renomeada sem atualizar nomes.py = ação que some do Histórico."""
    existentes = _rotas()
    listadas = [*nomes.ACOES, *nomes.REVELACOES, *nomes.ROTAS_DE_ROBO]
    faltando = [
        k for k in listadas
        if k not in existentes and not k[1].startswith("/api/marketing/")  # módulo opcional
    ]
    assert faltando == []


def test_sub_abas_de_cadastros_tem_nome():
    """M-148 (28/11/2026): Cadastros virou grupo com 11 sub-abas em /cadastros/<sub-aba>. Cada uma
    tem o nome dela no Histórico (o prefixo mais longo vence o "/cadastros" de antes); os endereços
    antigos continuam com o nome de antes, para os registros antigos. M-208 (01/12/2026): Produtos
    composição e Produtos modelo. M-533 (06/12/2026): Origem fiscal."""
    assert {
        caminho: nomes.tela_da_pagina(caminho)
        for caminho in (
            "/cadastros/categoria-venda",
            "/cadastros/centro-custo",
            "/cadastros/lojas-celular",
            "/cadastros/lojas-email",
            "/cadastros/lojas-servidor",
            "/cadastros/marcas",
            "/cadastros/origem-fiscal",
            "/cadastros/produtos-categoria",
            "/cadastros/produtos-composicao",
            "/cadastros/produtos-condicoes",
            "/cadastros/produtos-cor",
            "/cadastros/produtos-modelo",
            "/cadastros/redes-sociais",
            "/cadastros/tag-envio",
        )
    } == {
        # M-654 (08/12/2026): Venda categoria e Estoque … (eram Categoria de venda e Produtos …).
        # M-692 (10/12/2026): grupo › aba onde o nome mostrado mudou (Contas, Estoque, Venda).
        "/cadastros/categoria-venda": "Cadastros › Venda › Categoria",
        "/cadastros/centro-custo": "Cadastros › Conciliação › Centro de custo",
        "/cadastros/lojas-celular": "Cadastros › Contas › Celular",
        "/cadastros/lojas-email": "Cadastros › Contas › E-mail",
        "/cadastros/lojas-servidor": "Cadastros › Contas › Servidor",
        # M-857 (13/12/2026): Marcas virou Marketing › Marcas x sites (só o nome).
        "/cadastros/marcas": "Cadastros › Marketing › Marcas x sites",
        "/cadastros/origem-fiscal": "Cadastros › Estoque › Origem fiscal",
        "/cadastros/produtos-categoria": "Cadastros › Estoque › Categoria",
        "/cadastros/produtos-composicao": "Cadastros › Estoque › Composição",
        "/cadastros/produtos-condicoes": "Cadastros › Estoque › Condições",
        "/cadastros/produtos-cor": "Cadastros › Estoque › Cor",
        "/cadastros/produtos-modelo": "Cadastros › Estoque › Modelo",
        # M-719 (10/12/2026): Redes sociais virou Marcas x redes sociais (só o nome).
        "/cadastros/redes-sociais": "Cadastros › Marketing › Marcas x redes sociais",
        "/cadastros/tag-envio": "Cadastros › Estoque › Tag de envio",
    }
    assert nomes.tela_da_pagina("/cadastros") == "Cadastros"
    assert nomes.tela_da_pagina("/cadastro-produtos") == "Cadastros › Estoque"
    assert nomes.tela_da_pagina("/marcas") == "Cadastros › Marketing › Marcas x sites"


@pytest.mark.asyncio
async def test_toda_tabela_de_negocio_tem_o_gatilho(db):
    # O schema do conftest (DAVINCI_TEST_SCHEMA), não um nome fixo: cada lote
    # de testes roda no seu.
    from tests.conftest import TEST_SCHEMA

    sem = [
        r[0]
        for r in await db.execute(
            text(hsql.TABELAS_SEM_GATILHO),
            {"schema": TEST_SCHEMA, "gatilho": hsql.NOME_GATILHO},
        )
    ]
    # Só as tabelas dos models: outros testes criam tabelas avulsas no meio
    # da bateria (depois da instalação), e em produção o worker cobre essas.
    dos_models = {t.name for t in Base.metadata.sorted_tables}
    assert [t for t in hsql.a_cobrir(sem) if t in dos_models] == []
    com = {
        r[0]
        for r in await db.execute(
            text(
                "SELECT c.relname FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid"
                " JOIN pg_namespace n ON n.oid = c.relnamespace"
                " WHERE n.nspname = :schema AND t.tgname = :g"
            ),
            {"schema": TEST_SCHEMA, "g": hsql.NOME_GATILHO},
        )
    }
    for tabela in ("pricing_overrides", "companies", "store_info", "users", "historico_acesso"):
        assert tabela in com, tabela
    for tabela in ("historico_evento", "historico_alteracao", "background_jobs", "alerts"):
        assert tabela not in com, tabela
    # Atendimento: o que muda o comportamento da loja (modo, manual, respostas
    # prontas) aparece no Histórico; o que guarda texto de comprador, não.
    for tabela in (
        "atendimento_canais",
        "atendimento_regras",
        "atendimento_modelos",
        "atendimento_categorias",
        # 0430 (Zap): o app, a WABA e o número — pausar o envio, trocar a
        # etapa ou o token aparece para quem lê (os `*_enc` saem como arquivo).
        "atendimento_zap_apps",
        "atendimento_zap_contas",
        "atendimento_zap_numeros",
    ):
        assert tabela in com, tabela
    for tabela in (
        "atendimento_mensagens",
        "atendimento_rascunhos",
        "atendimento_avaliacoes",
        "atendimento_conversas",
        # Parte 2: índices do cartão "Cliente", escritos pela máquina (e a
        # avaliação com o usuário e o texto do comprador).
        "atendimento_pedidos_comprador",
        "atendimento_avaliacoes_loja",
        # 0353: a trilha da etiqueta já é ela mesma um histórico, e a
        # reclamação é o espelho da plataforma regravado pela máquina.
        "atendimento_etiquetas_historico",
        "atendimento_reclamacoes",
        # 0362: o retrato do lojista (carrinho), o comentário público e o
        # espelho da publicação, regravados pela máquina a cada leitura.
        "atendimento_carrinhos",
        "atendimento_publicacoes",
        "atendimento_comentarios",
        # 0430 (Zap): telefone/BSUID/nome do contato, o texto do cliente no
        # evento do webhook e o nome do arquivo da mídia — a exclusão LGPD
        # não pode deixar cópia no Histórico.
        "atendimento_zap_contatos",
        "atendimento_zap_eventos",
        "atendimento_zap_midias",
    ):
        assert tabela not in com, tabela


def test_zap_sem_corpo_e_fora_do_gatilho():
    """Zap (docs/zap/desenho.md §4.3): as rotas com corpo sensível não guardam
    o corpo, e só o app, a WABA e o número recebem o gatilho."""
    for caminho in (
        "/api/atendimento/zap/conversas/abc/modelo",
        "/api/atendimento/zap/conversas/abc/vinculo",
        "/api/atendimento/zap/contatos/abc/apagar",
        # O webhook da Meta (já era: `webhooks/`).
        "/api/webhooks/meta/whatsapp/123456",
    ):
        assert nomes.SEM_CORPO.search(caminho), caminho
    # O cadastro e o "pausar" ficam com o corpo (a máscara esconde o segredo).
    for caminho in (
        "/api/atendimento/zap/numeros/abc",
        "/api/atendimento/zap/numeros/pausar-todos",
        "/api/atendimento/zap/apps",
    ):
        assert not nomes.SEM_CORPO.search(caminho), caminho
    zap = [
        "atendimento_zap_apps",
        "atendimento_zap_contas",
        "atendimento_zap_numeros",
        "atendimento_zap_contatos",
        "atendimento_zap_eventos",
        "atendimento_zap_midias",
    ]
    assert hsql.a_cobrir(zap) == zap[:3]
    # As colunas cifradas do Zap são segredo para a máscara também.
    for coluna in ("segredo_enc", "verify_token_enc", "token_enc", "pin_enc"):
        assert e_segredo(coluna), coluna


@pytest.mark.asyncio
async def test_nome_da_linha_so_perde_token(db):
    """No rótulo/identificação só as regras de token valem: nome de produto
    com "Basic" ou código "PIN-001" continuam buscáveis."""
    for entrada, esperado in [
        ("Camiseta Basic Feminina", "Camiseta Basic Feminina"),
        ("PIN-001 senha: 1234", "PIN-001 senha: 1234"),
        ("link https://x.com/?token=abc123", "link https://x.com/?token=***"),
    ]:
        r = (await db.execute(text("SELECT historico_limpa_rotulo(:t)"), {"t": entrada})).scalar_one()
        assert r == esperado, entrada
