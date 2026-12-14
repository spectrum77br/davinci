# ruff: noqa: S608, E501 — SQL só com o nome fixo do schema (sem entrada de fora); as frases longas do SQL ficam inteiras
"""A carga da M-855 (S, Harry 13/12/2026, Prévia 152) — roda UMA vez, dentro da migration 0639.

Liberada pelo "publique" do Eduardo (13/12 21:40) nas condições da noite (sessoes_1412.md):
(a) rodar de novo não muda nada (cada passo só mexe no que ainda está no valor de antes);
(b) antes de mudar valor que já existe, o antigo vai para `<tabela>_bkp_1412`;
(c) o log mostra contagens antes/depois; (d) nada é apagado.

Passos:
1. flags do Atendimento: redes = 7buyers, charlots, uranyx; sites = charlots, uranyx (pelo NOME da
   marca, exato: "charlots park" não entra).
2. sac@charlotscom.br → sac@charlots.com.br em marca_emails e no sac_email.
3. emails da marca = sac_email + caixas SAC e Admin, minúsculos, A–Z, sem repetir (o login `email`
   não entra). Só nas marcas com a lista vazia.
4. dominios = "Domínio .br" + "Domínio", separados por vírgula/ponto e vírgula/espaço, A–Z, sem
   repetir. Só nas marcas com a lista vazia.
5. as linhas do Zap: um por telefone do Celular (cadastros tipo fone) e por número da Meta; o id do
   número ligado é o id do número da Meta.
6. os nomes dos 36 (pelo final de 4 dígitos; "vazio" = sem nome), só onde ainda não há nome; e o
   `nome_na_barra` dos ligados, só onde está vazio.
7. o símbolo das 6 redes (o desenho da Caixa), só onde ainda não há símbolo.

Funções síncronas (a migration roda com `op.get_bind()`); o teste chama com `conn.run_sync`.
"""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa

REDES_COM_ATENDIMENTO = ("7buyers", "charlots", "uranyx")
SITES_COM_ATENDIMENTO = ("charlots", "uranyx")
EMAIL_ERRADO = "sac@charlotscom.br"
EMAIL_CERTO = "sac@charlots.com.br"

# Final (4 dígitos) → nome. None = sem nome ("vazio" no texto).
NOMES_DOS_36: dict[str, str | None] = {
    "0710": "charlots",
    "3440": "poofy",
    "0342": "barbosa",
    "0343": "mini",
    "0361": "mega",
    "0424": "jlas2",
    "0529": "marquezini",
    "0634": "forpaper",
    "0767": "eron",
    "1238": "aguiar",
    "1368": "zorvex",
    "1532": "counhago",
    "1615": "velasco",
    "1764": "kia",
    "2124": None,
    "2234": "nexus",
    "2453": "vita",
    "2511": "injox",
    "2557": "kfa2",
    "2754": "jlas",
    "3004": "inova",
    "3420": "aguiar2",
    "0126": "luno",
    "0225": "eron2",
    "0779": None,
    "0941": "victor mei",
    "0972": "dream2",
    "0990": "atlas",
    "1021": "lucas mei",
    "1027": "alto",
    "1075": "oliveira",
    "1131": "fiore",
    "7003": "uranyx",
    "0005": "locagil",
    "5721": "agil",
    "0970": "7buyers",
}

_IG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="48" height="48">'
    '<defs><radialGradient id="g" cx="28%" cy="105%" r="140%">'
    '<stop offset="0" stop-color="#FDF497"/><stop offset="0.08" stop-color="#FDF497"/>'
    '<stop offset="0.45" stop-color="#FD5949"/><stop offset="0.62" stop-color="#D6249F"/>'
    '<stop offset="0.9" stop-color="#285AEB"/></radialGradient></defs>'
    '<rect x="2" y="2" width="20" height="20" rx="6" fill="url(#g)"/>'
    '<rect x="6.4" y="6.4" width="11.2" height="11.2" rx="3.4" fill="none" stroke="#fff" '
    'stroke-width="1.7"/>'
    '<circle cx="12" cy="12" r="2.7" fill="none" stroke="#fff" stroke-width="1.7"/>'
    '<circle cx="15.5" cy="8.5" r="0.95" fill="#fff"/></svg>'
)
_FB = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="48" height="48">'
    '<circle cx="12" cy="12" r="10" fill="#1877F2"/>'
    '<path d="M13.4 21.9v-7h2.3l.4-2.8h-2.7v-1.8c0-.8.3-1.4 1.4-1.4h1.4V6.4a17 17 0 0 0-2.1-.1'
    'c-2.1 0-3.5 1.3-3.5 3.6v2.2H8.3v2.8h2.3v7" fill="#fff"/></svg>'
)
_TIKTOK = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="48" height="48">'
    '<g fill="none" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round">'
    '<g stroke="#25F4EE" transform="translate(-0.9 -0.7)">'
    '<path d="M12.6 3.6v11.9a3.3 3.3 0 1 1-3.3-3.3"/><path d="M12.6 3.6c.5 2.5 2.3 4.1 4.9 4.3"/></g>'
    '<g stroke="#FE2C55" transform="translate(0.9 0.7)">'
    '<path d="M12.6 3.6v11.9a3.3 3.3 0 1 1-3.3-3.3"/><path d="M12.6 3.6c.5 2.5 2.3 4.1 4.9 4.3"/></g>'
    '<g stroke="#111111">'
    '<path d="M12.6 3.6v11.9a3.3 3.3 0 1 1-3.3-3.3"/><path d="M12.6 3.6c.5 2.5 2.3 4.1 4.9 4.3"/></g>'
    "</g></svg>"
)
_SHOPEE = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="48" height="48">'
    '<path d="M8.2 7.6V6.6a3.8 3.8 0 0 1 7.6 0v1" fill="none" stroke="#EE4D2D" stroke-width="1.9" '
    'stroke-linecap="round"/>'
    '<path d="M3.9 7.4h16.2l-1.05 12.5a2 2 0 0 1-2 1.85H6.95a2 2 0 0 1-2-1.85z" fill="#EE4D2D"/>'
    '<text x="12" y="18.4" text-anchor="middle" font-size="10.5" font-weight="700" '
    'font-family="Arial, Helvetica, sans-serif" fill="#fff">S</text></svg>'
)
# YouTube e X: a Caixa não tem desenho deles; desenho simples no mesmo estilo (a cor da rede).
_YOUTUBE = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="48" height="48">'
    '<rect x="1.5" y="5" width="21" height="14" rx="4" fill="#FF0000"/>'
    '<path d="M10 8.8v6.4l5.6-3.2z" fill="#fff"/></svg>'
)
_X = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="48" height="48">'
    '<rect x="2" y="2" width="20" height="20" rx="5" fill="#000"/>'
    '<path d="M7 6.5h2.9l7.1 11h-2.9z" fill="#fff"/>'
    '<path d="M16.4 6.5h1.5l-5.2 5.9-.8-1.2zM7.4 17.5l4.6-5.2.8 1.2-3.9 4z" fill="#fff"/></svg>'
)
DESENHO_DAS_REDES: dict[str, str] = {
    "instagram": _IG,
    "facebook": _FB,
    "tiktok": _TIKTOK,
    "shopee": _SHOPEE,
    "youtube": _YOUTUBE,
    "twitter": _X,
}

# Os dígitos do telefone sem o 55 do Brasil (o Celular guarda "11951090424"; a Meta, "+55 11 …").
_DIGITOS = (
    "CASE WHEN length(regexp_replace({c}, '\\D', '', 'g')) >= 12 "
    "AND regexp_replace({c}, '\\D', '', 'g') LIKE '55%' "
    "THEN substr(regexp_replace({c}, '\\D', '', 'g'), 3) "
    "ELSE regexp_replace({c}, '\\D', '', 'g') END"
)


def _um(conn: Any, sql: str, **params: Any) -> int:
    return int(conn.execute(sa.text(sql), params).scalar() or 0)


def contagens(conn: Any, schema: str) -> dict[str, int]:
    """O retrato que o log mostra antes e depois."""
    s = schema
    return {
        "marcas_atendimento_redes": _um(
            conn, f"SELECT count(*) FROM {s}.marcas WHERE atendimento_redes"
        ),
        "marcas_atendimento_sites": _um(
            conn, f"SELECT count(*) FROM {s}.marcas WHERE atendimento_sites"
        ),
        "marcas_com_emails": _um(conn, f"SELECT count(*) FROM {s}.marcas WHERE emails <> '{{}}'"),
        "emails_na_lista": _um(
            conn, f"SELECT coalesce(sum(cardinality(emails)), 0) FROM {s}.marcas"
        ),
        "marcas_com_dominios": _um(
            conn, f"SELECT count(*) FROM {s}.marcas WHERE dominios <> '{{}}'"
        ),
        "dominios_na_lista": _um(
            conn, f"SELECT coalesce(sum(cardinality(dominios)), 0) FROM {s}.marcas"
        ),
        "email_errado": _um(
            conn,
            f"SELECT (SELECT count(*) FROM {s}.marca_emails WHERE lower(email) = :e) "
            f"+ (SELECT count(*) FROM {s}.marcas WHERE lower(sac_email) = :e)",
            e=EMAIL_ERRADO,
        ),
        "zap_linhas": _um(conn, f"SELECT count(*) FROM {s}.atendimento_zap_linhas"),
        "zap_linhas_com_nome": _um(
            conn, f"SELECT count(*) FROM {s}.atendimento_zap_linhas WHERE nome IS NOT NULL"
        ),
        "zap_numeros_com_nome_na_barra": _um(
            conn,
            f"SELECT count(*) FROM {s}.atendimento_zap_numeros WHERE nome_na_barra IS NOT NULL",
        ),
        "redes_com_simbolo": _um(
            conn, f"SELECT count(*) FROM {s}.redes_sociais_cadastro WHERE simbolo IS NOT NULL"
        ),
        "celular_fones": _um(conn, f"SELECT count(*) FROM {s}.cadastros WHERE tipo = 'fone'"),
        "marca_emails": _um(conn, f"SELECT count(*) FROM {s}.marca_emails"),
        "marcas": _um(conn, f"SELECT count(*) FROM {s}.marcas"),
    }


def _backups(conn: Any, s: str) -> None:
    conn.execute(
        sa.text(
            f"CREATE TABLE IF NOT EXISTS {s}.marcas_bkp_1412 ("
            "id uuid PRIMARY KEY, sac_email text, atendimento_redes boolean, "
            "atendimento_sites boolean, emails text[], dominios text[], "
            "salvo_em timestamptz NOT NULL DEFAULT now())"
        )
    )
    conn.execute(
        sa.text(
            f"CREATE TABLE IF NOT EXISTS {s}.marca_emails_bkp_1412 ("
            "id uuid PRIMARY KEY, marca_id uuid, tipo text, email text, "
            "salvo_em timestamptz NOT NULL DEFAULT now())"
        )
    )
    conn.execute(
        sa.text(
            f"CREATE TABLE IF NOT EXISTS {s}.atendimento_zap_numeros_bkp_1412 ("
            "id uuid PRIMARY KEY, nome_na_barra text, salvo_em timestamptz NOT NULL DEFAULT now())"
        )
    )
    # O valor de ANTES (rodar de novo não sobrescreve a cópia: ON CONFLICT DO NOTHING).
    conn.execute(
        sa.text(
            f"INSERT INTO {s}.marcas_bkp_1412 (id, sac_email, atendimento_redes, atendimento_sites, "
            f"emails, dominios) SELECT id, sac_email, atendimento_redes, atendimento_sites, emails, "
            f"dominios FROM {s}.marcas ON CONFLICT (id) DO NOTHING"
        )
    )
    conn.execute(
        sa.text(
            f"INSERT INTO {s}.marca_emails_bkp_1412 (id, marca_id, tipo, email) "
            f"SELECT id, marca_id, tipo, email FROM {s}.marca_emails ON CONFLICT (id) DO NOTHING"
        )
    )
    conn.execute(
        sa.text(
            f"INSERT INTO {s}.atendimento_zap_numeros_bkp_1412 (id, nome_na_barra) "
            f"SELECT id, nome_na_barra FROM {s}.atendimento_zap_numeros ON CONFLICT (id) DO NOTHING"
        )
    )


def executar(conn: Any, schema: str) -> dict[str, Any]:
    """Os 7 passos. Devolve {antes, depois, feitos} (feitos = linhas mexidas por passo)."""
    s = schema
    antes = contagens(conn, s)
    _backups(conn, s)
    feitos: dict[str, int] = {}

    # 1. flags (pelo nome exato, minúsculo)
    feitos["flag_redes"] = conn.execute(
        sa.text(
            f"UPDATE {s}.marcas SET atendimento_redes = true "
            "WHERE lower(btrim(nome)) = ANY(:nomes) AND NOT atendimento_redes"
        ),
        {"nomes": list(REDES_COM_ATENDIMENTO)},
    ).rowcount
    feitos["flag_sites"] = conn.execute(
        sa.text(
            f"UPDATE {s}.marcas SET atendimento_sites = true "
            "WHERE lower(btrim(nome)) = ANY(:nomes) AND NOT atendimento_sites"
        ),
        {"nomes": list(SITES_COM_ATENDIMENTO)},
    ).rowcount

    # 2. o e-mail errado (as cópias já estão no bkp)
    feitos["email_errado_caixas"] = conn.execute(
        sa.text(f"UPDATE {s}.marca_emails SET email = :certo WHERE lower(btrim(email)) = :errado"),
        {"certo": EMAIL_CERTO, "errado": EMAIL_ERRADO},
    ).rowcount
    feitos["email_errado_sac_email"] = conn.execute(
        sa.text(
            f"UPDATE {s}.marcas SET sac_email = :certo WHERE lower(btrim(sac_email)) = :errado"
        ),
        {"certo": EMAIL_CERTO, "errado": EMAIL_ERRADO},
    ).rowcount

    # 3. a lista de e-mails (sem o login)
    feitos["emails"] = conn.execute(
        sa.text(
            f"UPDATE {s}.marcas m SET emails = x.lista FROM ("
            "  SELECT id, array_agg(DISTINCT e ORDER BY e) AS lista FROM ("
            f"    SELECT id, lower(btrim(sac_email)) AS e FROM {s}.marcas "
            "     WHERE sac_email IS NOT NULL AND btrim(sac_email) <> ''"
            "    UNION ALL"
            f"    SELECT marca_id, lower(btrim(email)) FROM {s}.marca_emails "
            "     WHERE tipo IN ('sac', 'admin') AND btrim(email) <> ''"
            "  ) t GROUP BY id"
            ") x WHERE m.id = x.id AND m.emails = '{}'"
        )
    ).rowcount

    # 4. os domínios numa lista
    feitos["dominios"] = conn.execute(
        sa.text(
            f"UPDATE {s}.marcas m SET dominios = x.lista FROM ("
            "  SELECT id, array_agg(DISTINCT d ORDER BY d) AS lista FROM ("
            "    SELECT id, lower(btrim(p)) AS d FROM ("
            "      SELECT id, regexp_split_to_table(coalesce(dominio_br, '') || ',' || "
            f"coalesce(dominio, ''), '[,;\\s]+') AS p FROM {s}.marcas"
            "    ) a WHERE btrim(p) <> ''"
            "  ) t GROUP BY id"
            ") x WHERE m.id = x.id AND m.dominios = '{}'"
        )
    ).rowcount

    # 5. as linhas do Zap: primeiro os números da Meta (o id é o do número), depois o Celular.
    dig_meta = _DIGITOS.format(c="n.display_phone_number")
    feitos["zap_linhas_meta"] = conn.execute(
        sa.text(
            f"INSERT INTO {s}.atendimento_zap_linhas (id, telefone, created_at, updated_at) "
            f"SELECT n.id, {dig_meta}, now(), now() FROM {s}.atendimento_zap_numeros n "
            f"WHERE {dig_meta} <> '' AND length({dig_meta}) <= 20 "
            "ON CONFLICT DO NOTHING"
        )
    ).rowcount
    dig_cel = _DIGITOS.format(c="c.codigo")
    feitos["zap_linhas_celular"] = conn.execute(
        sa.text(
            f"INSERT INTO {s}.atendimento_zap_linhas (id, telefone, created_at, updated_at) "
            f"SELECT DISTINCT ON ({dig_cel}) gen_random_uuid(), {dig_cel}, now(), now() "
            f"FROM {s}.cadastros c WHERE c.tipo = 'fone' AND {dig_cel} <> '' "
            f"AND length({dig_cel}) <= 20 "
            "ON CONFLICT DO NOTHING"
        )
    ).rowcount

    # 6. os nomes (onde ainda não há) e o nome_na_barra dos ligados (onde está vazio)
    pares = [(f, n) for f, n in NOMES_DOS_36.items() if n]
    feitos["zap_nomes"] = 0
    for final, nome in pares:
        feitos["zap_nomes"] += conn.execute(
            sa.text(
                f"UPDATE {s}.atendimento_zap_linhas l SET nome = :nome, updated_at = now() "
                "WHERE right(l.telefone, 4) = :final AND l.nome IS NULL "
                f"AND NOT EXISTS (SELECT 1 FROM {s}.atendimento_zap_linhas o "
                "  WHERE o.id <> l.id AND lower(o.nome) = :nome) "
                f"AND (SELECT count(*) FROM {s}.atendimento_zap_linhas q "
                "  WHERE right(q.telefone, 4) = :final) = 1"
            ),
            {"nome": nome, "final": final},
        ).rowcount
    feitos["zap_nome_na_barra"] = conn.execute(
        sa.text(
            f"UPDATE {s}.atendimento_zap_numeros n SET nome_na_barra = l.nome "
            f"FROM {s}.atendimento_zap_linhas l "
            "WHERE l.id = n.id AND l.nome IS NOT NULL AND n.nome_na_barra IS NULL"
        )
    ).rowcount

    # 7. o símbolo das redes
    feitos["redes_simbolo"] = 0
    for codigo, svg in DESENHO_DAS_REDES.items():
        feitos["redes_simbolo"] += conn.execute(
            sa.text(
                f"UPDATE {s}.redes_sociais_cadastro SET simbolo = :svg, "
                "simbolo_mime = 'image/svg+xml', simbolo_em = now() "
                "WHERE codigo = :codigo AND simbolo IS NULL"
            ),
            {"svg": svg.encode("utf-8"), "codigo": codigo},
        ).rowcount

    return {"antes": antes, "depois": contagens(conn, s), "feitos": feitos}


def imprimir(resultado: dict[str, Any]) -> None:
    """O log da migration: antes → depois e o que cada passo mexeu."""
    print("== carga M-855 (0639): antes -> depois")  # noqa: T201
    for k, v in resultado["antes"].items():
        print(f"   {k}: {v} -> {resultado['depois'][k]}")  # noqa: T201
    print("== carga M-855 (0639): linhas mexidas por passo")  # noqa: T201
    for k, v in resultado["feitos"].items():
        print(f"   {k}: {v}")  # noqa: T201
