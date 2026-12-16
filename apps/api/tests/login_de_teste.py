"""O que os testes do login usam (M-948, M-950 e M-951): um Redis de mentira, a fila de e-mail de
mentira e as pessoas com senha. Tudo inventado."""

import time
from datetime import UTC, datetime, timedelta

from app.models import User, UserRole, UserStatus
from app.security.password import hash_password


class RedisDeMentira:
    """Só o que o login usa. `agora` anda junto com o relógio da trava (Relogio)."""

    def __init__(self) -> None:
        self.dados: dict[str, object] = {}
        self.fim: dict[str, float] = {}
        self.agora = time.time

    def _vivo(self, k: str):
        if k in self.fim and self.fim[k] <= self.agora():
            self.dados.pop(k, None)
            self.fim.pop(k, None)
        return self.dados.get(k)

    async def get(self, k):
        return self._vivo(k)

    async def set(self, k, v, ex=None):
        self.dados[k] = str(v)
        if ex:
            self.fim[k] = self.agora() + ex
        return True

    async def incr(self, k):
        n = int(self._vivo(k) or 0) + 1
        self.dados[k] = str(n)
        return n

    async def expire(self, k, s, nx=False):
        if self._vivo(k) is None or (nx and k in self.fim):
            return 0
        self.fim[k] = self.agora() + s
        return 1

    async def delete(self, *chaves):
        tinha = [k for k in chaves if self._vivo(k) is not None]
        for k in tinha:
            self.dados.pop(k)
            self.fim.pop(k, None)
        return len(tinha)

    async def ttl(self, k):
        if self._vivo(k) is None:
            return -2
        # O Redis arredonda o que falta para o segundo mais perto.
        return round(self.fim[k] - self.agora()) if k in self.fim else -1

    async def zrange(self, k, _i, _f, withscores=False):
        z = sorted((self._vivo(k) or {}).items(), key=lambda x: x[1])
        return z[:1] if withscores else [m for m, _ in z[:1]]

    def pipeline(self):
        return _Fila(self)


class _Fila:
    def __init__(self, r: RedisDeMentira) -> None:
        self.r, self.passos = r, []

    def zremrangebyscore(self, k, de, ate):
        self.passos.append(("corta", k, de, ate))

    def zadd(self, k, m):
        self.passos.append(("poe", k, m))

    def zcard(self, k):
        self.passos.append(("conta", k))

    def expire(self, k, s):
        self.passos.append(("expira", k, s))

    async def execute(self):
        saida = []
        for nome, k, *resto in self.passos:
            z = self.r._vivo(k)
            if z is None:
                z = self.r.dados[k] = {}
            if nome == "corta":
                for m in [m for m, p in z.items() if resto[0] <= p <= resto[1]]:
                    del z[m]
            elif nome == "poe":
                # Dois no mesmo milissegundo teriam a mesma chave no Redis: aqui contam dois.
                for m, p in resto[0].items():
                    z[f"{m}:{len(z)}"] = p
            elif nome == "expira":
                self.r.fim[k] = self.r.agora() + resto[0]
            saida.append(len(z))
        return saida


class Relogio:
    def __init__(self) -> None:
        self.andou = timedelta()

    def __call__(self) -> datetime:
        return datetime.now(UTC) + self.andou

    def andar(self, **quanto) -> None:
        self.andou += timedelta(**quanto)

    def segundos(self) -> float:
        return time.time() + self.andou.total_seconds()


class FilaDeEmail:
    def __init__(self) -> None:
        self.codigos: list[dict] = []

    async def enqueue_job(self, _nome, **dados):
        self.codigos.append(dados)


_IP = iter(range(1, 10**6))


async def entrar(client, corpo: dict):
    """POST /api/auth/login sem o cookie de antes. Um IP por tentativa: o limite por IP tem o teste
    dele."""
    client.cookies.clear()
    ip = f"10.1.{(n := next(_IP)) // 250}.{n % 250}"
    return await client.post("/api/auth/login", json=corpo, headers={"x-forwarded-for": ip})


async def pessoa(
    db,
    nome: str | None,
    *,
    senha: str | None = "senha-de-hoje",
    email: str | None = None,
    role: UserRole = UserRole.USER,
    status: UserStatus = UserStatus.ACTIVE,
    **campos,
) -> User:
    email = email or f"{(nome or 'sem-nome').replace(' ', '.').lower()}@davinci-test.com"
    u = User(
        open_id=f"email:{email}",
        email=email,
        name=nome,
        role=role,
        status=status,
        permissions=campos.pop("permissions", {}),
        password_hash=hash_password(senha) if senha else None,
        **campos,
    )
    db.add(u)
    await db.commit()
    return u
