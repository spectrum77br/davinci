# M-306 — Robô da nota do Mercado Livre: consultar o DaVinci antes de emitir

Para o dono passar ao robô (Eduardo). O DaVinci só RESPONDE; quem pula o pedido é o robô.
A consulta não grava nada, não muda a situação do pedido e não devolve dado de cliente.

## 1. Endereço e acesso

- `POST https://app.hadken.com/api/nf-bloqueio-robo/consultar`
- Cabeçalhos:
  - `Content-Type: application/json`
  - `X-NF-Bloqueio-Token: <token>` — o mesmo valor de `NF_BLOQUEIO_ROBO_TOKEN` do servidor.
    A equipe gera (ex.: `openssl rand -hex 32`), põe no `.env` da api e entrega ao robô.
    Guardar só no `.env` do robô; não serve para nenhuma outra rota do DaVinci.
- Enquanto o token do servidor estiver vazio (como nasce), a rota responde 503: é o "ainda não ligado".

## 2. Corpo

```json
{"pedidos": ["2000019939025126", "311870"]}
```

- Até **50** números por chamada (51 ou mais: 422). Mais pedidos: chamar de 50 em 50.
- Cada número pode ser o do **pedido no DaVinci** (ex.: `311870`) ou o do **Mercado Livre**
  (ex.: `2000019939025126`, o número da venda). Texto ou número sem aspas: tanto faz.
- Usar o número da venda, não o do pacote/carrinho. Se o DaVinci não achar, a resposta diz
  `achado: false` (ver o item 4).

## 3. Resposta (200)

```json
{"pedidos": [
  {"numero": "2000019939025126", "achado": true,  "bloqueado": true,  "texto": "Falta o NCM: dg1021.pi"},
  {"numero": "311871",           "achado": true,  "bloqueado": false, "texto": null},
  {"numero": "999999",           "achado": false, "bloqueado": false, "texto": null}
]}
```

- Um item por número enviado, **na mesma ordem** e com o número como foi enviado.
- `bloqueado: true` só quando o DaVinci segura o pedido AGORA: Em aberto, sem nota, sem etiqueta,
  fora da fila e com produto sem DUIMP ou sem NCM numa chave em "ativo". Dois pedidos no mesmo
  número: `true` se um deles estiver.
- `texto`: o que falta, para o registro do robô ("Falta a DUIMP: ucm001m1.110",
  "Falta o NCM: dg1021.pi", "Faltam a DUIMP e o NCM: uco001m1.220").

## 4. O que o robô faz com a resposta

A cada passada, ANTES de emitir: junta os pedidos que vai emitir, consulta de 50 em 50, com
**timeout de 10 segundos** por chamada. Não guarda a resposta de uma passada para a outra.

| Resposta | O robô |
|---|---|
| `bloqueado: true` | **Pula só esse pedido**: não emite, não marca erro, não gasta tentativa, não muda a situação, não escreve no pedido (nem nas Observações). Segue com os outros e pergunta de novo na passada seguinte. Registro: `pulado <numero>: <texto>`. |
| `bloqueado: false` (achado) | Emite como hoje. |
| `achado: false` | Emite como hoje, com uma linha no registro (`DaVinci não achou <numero>`). |
| Erro: qualquer status diferente de 200 (403, 413, 422, 503, 5xx), resposta que não é JSON, número faltando na resposta, ou 10 s sem resposta | Emite como hoje, com uma linha no registro (o status ou "sem resposta"). **Nunca segurar por erro.** |

Cadastrou a DUIMP/NCM no produto: na passada seguinte vem `false` e a nota sai sozinha.

Códigos de erro (campo `detail.code`):

- 503 `nf_bloqueio_robo_desligado` — token do servidor vazio (ainda não ligado);
- 403 `nf_bloqueio_robo_sem_acesso` — sem o cabeçalho ou token errado;
- 422 `nf_bloqueio_robo_pedidos_demais` — mais de 50; 422 `corpo_invalido` — corpo fora do formato;
- 413 `corpo_grande_demais`;
- 503 `nf_bloqueio_robo_falhou` — erro no DaVinci (o robô segue como hoje).

## 5. Exemplo

```bash
curl -sS -m 10 -X POST https://app.hadken.com/api/nf-bloqueio-robo/consultar \
  -H "Content-Type: application/json" \
  -H "X-NF-Bloqueio-Token: $NF_BLOQUEIO_ROBO_TOKEN" \
  -d '{"pedidos": ["2000019939025126"]}'
```

```python
import requests

def bloqueados(numeros, token, log):
    """Os números que o DaVinci segura agora. Erro ou demora: nenhum (emite como hoje)."""
    presos = set()
    for i in range(0, len(numeros), 50):
        lote = [str(n) for n in numeros[i:i + 50]]
        try:
            r = requests.post(
                "https://app.hadken.com/api/nf-bloqueio-robo/consultar",
                json={"pedidos": lote},
                headers={"X-NF-Bloqueio-Token": token},
                timeout=10,
            )
            r.raise_for_status()
            itens = r.json()["pedidos"]
        except Exception as e:
            log(f"consulta ao DaVinci falhou ({e}); emite como hoje: {lote}")
            continue
        for item in itens:
            if item.get("bloqueado") is True:
                presos.add(item["numero"])
                log(f"pulado {item['numero']}: {item.get('texto')}")
            elif item.get("achado") is False:
                log(f"DaVinci não achou {item['numero']}; emite como hoje")
    return presos
```

## 6. Ordem para ligar

1. A equipe põe o token no `.env` da api e recria a api (a rota passa de 503 para 200).
2. O robô passa a consultar. Com as chaves `NF_EXIGIR_DUIMP` / `NF_EXIGIR_NCM` desligadas (como
   nascem), a resposta é sempre `bloqueado: false` — o robô emite como hoje. Serve para conferir
   que os números batem (`achado: true` nos pedidos do ML).
3. Só depois a equipe liga as chaves (antes em "observar", com o ok do dono na conferência do
   dia). Em "observar" continua `false` para todos; só "ativo" segura.

Cuidados:

- Chave em "ativo" sem o robô consultando: o Painel diz "Bloqueado", mas a nota do ML pode sair.
- Flex e coleta entram na regra: pedido pulado pode perder o prazo de envio.
- Antes de ligar, o Eduardo responde (M-306, item 1): (a) a nota do ML sai do robô dele, do
  executor da fila ou dos dois; (b) se o robô consegue consultar antes de cada nota, e com que
  número; (c) se volta a pegar o pedido que pulou; (d) se o DaVinci vê a nota que ele emite; (e) se
  ele emite de outra plataforma (a consulta vale para qualquer pedido do DaVinci).
