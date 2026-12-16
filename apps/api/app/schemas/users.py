from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, EmailStr, Field, field_validator

from app.schemas.permissions import Permissions

# O número da equipe de Cadastros › Venda › Equipe (M-920: quem confere se ela existe é a rota,
# `services/equipes.conferir_equipes`). Só na CONTA desde a M-977 (16/12/2026: a Equipe única da
# pessoa saiu): anda junto com a equipe de vendas (`store_info.sales_team` = número + 100), ver
# `team_scope.equipe_de_vendas`. Sem teto também na resposta: número gravado que a API não aceita
# devolver é erro 500 em Contas.
CommercialTeam = Annotated[int, Field(strict=True, ge=1)]


# As tags do CÓDIGO que o campo de estoque das Contas aceita (schemas/pricing.py,
# normaliza_tags_estoque). Não são as da pessoa: desde a M-949 (15/12/2026) `users.stock_tags`
# guarda as tags de ENVIO, conferidas no cadastro Tag de envio (routers/users._tags_de_envio).
STOCK_TAGS = ("ci", "pi", "ra", "sa", "sp", "us", "cd", "fake", "mala", "eletro", "insumos")


def _normalize_sales_teams(raw: list | None) -> list[int] | None:
    """Coerce ints/strings → positive ints; dedupe; sort ascending.
    Empty list becomes None so the DB stays null when the admin clears
    all teams."""
    if raw is None:
        return None
    out: list[int] = []
    seen: set[int] = set()
    for v in raw:
        try:
            if isinstance(v, bool):  # bool é subclasse de int, descartar
                continue
            n = int(v)
        except (TypeError, ValueError):
            continue
        if n > 0 and n not in seen:
            seen.add(n)
            out.append(n)
    return sorted(out) or None


def _normalize_marketing_teams(raw: list | None) -> list[str] | None:
    """Nomes livres de equipe de marketing: strip, descarta vazios,
    dedupe case-insensitive (mantém a grafia da primeira ocorrência),
    ordena. Lista vazia vira None — espelha _normalize_sales_teams."""
    if raw is None:
        return None
    out: dict[str, str] = {}
    for v in raw:
        if not isinstance(v, str):
            continue
        t = v.strip()[:64]
        if t and t.lower() not in out:
            out[t.lower()] = t
    return sorted(out.values(), key=str.lower) or None


class GrupoDoUsuario(BaseModel):
    id: int
    nome: str


class UserOut(BaseModel):
    id: str
    open_id: str
    email: EmailStr | None
    name: str | None = None
    role: str
    status: str
    tuta: str | None = None
    upseller: str | None = None
    bling_login: str | None = None
    adspower: str | None = None
    threema: str | None = None
    # As tags de ENVIO da pessoa, sem o ponto (M-949): o que ela vê do estoque.
    stock_tags: list[str] | None = None
    sales_teams: list[int] | None = None
    marketing_teams: list[str] | None = None
    # Os centros de custo que a pessoa vê (M-982): os id de Cadastros › Centro de custo;
    # null = todos.
    centros_custo: list[str] | None = None
    permissions: dict
    # Os grupos de permissão da pessoa (Cadastros › Usuários grupos, 08/12/2026), em A–Z. Com
    # grupo, `permissions` é a soma deles; sem nenhum, é o que a pessoa já tinha.
    grupos: list[GrupoDoUsuario] = Field(default_factory=list)
    # Apenas indica se há senha definida — o hash nunca sai da API.
    has_password: bool = False
    last_login_at: datetime | None = None
    disabled_at: datetime | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class UserListOut(BaseModel):
    items: list[UserOut]
    total: int
    page: int
    per_page: int


class UserCreate(BaseModel):
    # Opcional desde a M-950: a pessoa entra pelo nome, que é obrigatório e não repete
    # (services/nome_usuario, conferido no router).
    email: EmailStr | None = None
    name: str | None = Field(default=None, max_length=255)
    # Senha inicial opcional. Se omitida, o usuário entra por OTP até um
    # admin definir uma senha. A regra da senha (services/senha_trava) é
    # conferida no router.
    password: str | None = Field(default=None, max_length=128)
    tuta: str | None = None
    upseller: str | None = None
    bling_login: str | None = None
    adspower: str | None = None
    threema: str | None = None
    stock_tags: list[str] | None = None
    sales_teams: list[int] | None = None
    marketing_teams: list[str] | None = None
    permissions: Permissions | None = None

    @field_validator("email", mode="before")
    @classmethod
    def _email_vazio(cls, v: object) -> object:
        return None if isinstance(v, str) and not v.strip() else v


class PasswordSet(BaseModel):
    password: str = Field(max_length=128)


class UserPatch(BaseModel):
    name: str | None = Field(default=None, max_length=255)
    email: EmailStr | None = None
    tuta: str | None = None
    upseller: str | None = None
    bling_login: str | None = None
    adspower: str | None = None
    threema: str | None = None
    # As tags do cadastro Tag de envio (M-949); [] / null limpa. Valor fora dele: 422 tag_invalida.
    stock_tags: list[str] | None = None
    # Pass a list of positive integers or [] / null to clear. Backend
    # dedupes/sorts/drops non-positives.
    sales_teams: list[int] | None = None
    marketing_teams: list[str] | None = None
    # M-982: os centros de custo que a pessoa vê (os id de Cadastros › Centro de custo). null =
    # todos (também os criados depois); todos marcados também grava null; [] é recusado
    # (centro_obrigatorio); id que não existe, centro_inexistente. Administrador: só null.
    centros_custo: list[str] | None = Field(default=None, max_length=500)
    status: str | None = Field(default=None, pattern="^(pending|active|suspended)$")


class PermissionsPatch(BaseModel):
    permissions: Permissions


class GruposDoUsuarioIn(BaseModel):
    grupo_ids: list[int] = Field(default_factory=list, max_length=200)


class MePermissionsOut(BaseModel):
    role: str
    is_admin: bool
    permissions: dict
