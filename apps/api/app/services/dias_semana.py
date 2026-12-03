"""Os dias da semana como a pessoa lê (M-356): 0 = segunda … 6 = domingo, o `date.weekday()` do
Python. A tela da janela "Regras de prioridade" escreve do mesmo jeito."""

from __future__ import annotations

from collections.abc import Iterable

NOMES = ("Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom")


def texto_dias(dias: Iterable[int]) -> str:
    """Os sete: "Todos os dias"; três ou mais seguidos: "Seg a Sex"; o resto: "Seg, Qua e Sex"."""
    lista = sorted({d for d in dias if 0 <= d < len(NOMES)})
    if not lista:
        return "—"
    if len(lista) == len(NOMES):
        return "Todos os dias"
    if len(lista) >= 3 and lista[-1] - lista[0] == len(lista) - 1:
        return f"{NOMES[lista[0]]} a {NOMES[lista[-1]]}"
    nomes = [NOMES[d] for d in lista]
    return nomes[0] if len(nomes) == 1 else f"{', '.join(nomes[:-1])} e {nomes[-1]}"
