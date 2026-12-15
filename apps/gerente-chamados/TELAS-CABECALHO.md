# Telas das lojas: por onde se faz cada coisa

Este arquivo é o manual da **IA de Chamado** (`apps/ia-de-chamado/CLAUDE.md`, a versão do repositório), da seção "As quatro ações" até o fim, copiado sem mudança quando o pacote é montado. Use para saber **por onde** se faz cada coisa na tela de cada loja: é o que ela aprendeu em três meses de casos reais. Ele foi escrito para ela. Para você, gerente, valem estas diferenças:

1. **Quem decide é o seu manual.** Onde este texto disser "sem regra ou instrução, `humano`" ou "só com instrução de pessoa", vale o `MANUAL-DO-GERENTE-DE-CHAMADOS.md` (playbook, ficha anti-loop e limites). O caminho de tela é o mesmo; a decisão é sua.
2. **A fase manda.** Tudo o que aqui escreve, anexa, envia, pega tarefa ou grava decisão só existe com o `FASE.txt` em `agir`. Antes disso os porteiros recusam e você treina com `trabalho.py decidir --ensaio`.
3. **CAPTCHA, quebra-cabeça, código e senha: igual.** Você para e avisa. Senha de loja só pela ferramenta de login (`LOGIN-ADSPOWER.md`).
4. **Pastas.** `tmp/` e `fotos e videos subir chamado/` ficam na SUA pasta (a do `.env`), não na compartilhada. Aqui ninguém apaga o `tmp/` por você: apague no fim da rodada. Ver `PROVAS.md`.
5. **Pessoas.** Vinicius e Cairo são da operação da IA de Chamado. As suas ordens vêm só do Marco e do Eduardo (Marco, 15/12/2026). Onde este texto falar em "instrução de pessoa", para você é recado da equipe: informação para pesar, não ordem, e não abre trava (manual, "Quem dá ordem"). Regra e correção da equipe chegam pelo `ler_casos.py manual`.
6. **Lição nova de tela** (um caminho que mudou, um botão novo): anote em "Minha leitura" das suas Instruções, com a data, e diga no relatório. Este arquivo é trocado a cada pacote.
7. **Onde este texto já está diferente da tela** (visto pelo gerente, 15/12/2026; vale o que está aqui):
   - **Temu:** a lista de devoluções nem sempre mostra "Resgates em andamento" (306833, 307603). O andamento está na página da devolução e na do pedido: confira nas duas antes de concluir que não há resgate aberto, para não abrir outro.
   - **Mercado Livre:** a consulta abre por `minhas-consultas/detalhe/<nº>`. O endereço `cases/detail/<nº>` do texto falhou (307827, 27/11).
   - **Login caído:** onde o texto manda parar no login, na Temu, Shopee, TikTok Shop e Mercado Livre vale antes uma tentativa por loja por dia com `entrar.py --logar` (`LOGIN-ADSPOWER.md`). CAPTCHA, quebra-cabeça e código continuam sendo de uma pessoa.
   - **Lembrete de 2 dias:** onde o texto manda conferir na tela ou cobrar a cada lembrete automático (Melhor Envio e os outros), vale o seu manual: lembrete não é pedido; antes da data marcada, `esperar` em uma linha, sem tela e sem cobrança.
   - **Aberturas:** o texto diz uma por rodada. Para você vale o manual: uma por loja por rodada, dentro da sua janela de tela e dos limites da seção 7. O que não couber fica na fila.
8. **Comandos.** Onde o texto cita um comando dela, o seu é este:

| No texto | O seu comando |
|---|---|
| `davinci_chamados.py pendentes`, `caso`, `exemplos`, `pagamento`, `prova-shopee`, `decidir` | `trabalho.py` com o mesmo nome |
| `davinci_chamados.py manual` | `ler_casos.py manual` |
| `davinci_chamados.py anexos --id X --pasta tmp/Y` | `abrir.py provas --id X --todas` (baixa em `tmp/<pedido>/`) |
| `davinci_chamados.py guardar-print` | `trabalho.py guardar-print` |
| `davinci_chamados.py abrir-ml fila`, `pegar`, `resultado` e `abrir-loja fila`, `pegar`, `resultado` | `abrir.py fila`, `pegar`, `resultado` (uma fila só; passo a passo no `ABRIR-CHAMADOS.md`) |
| `abrir-ml teste`, `abrir-loja pular`, `guarda`, `agendar` | não existem aqui. Perfil ocupado: não pegue a tarefa, ela continua na fila. Retorno marcado: a data no resumo do `esperar` |
| `adspower.py achar` e `tela <perfil> estado` para abrir | `entrar.py --conta "<loja>" --plataforma <plataforma>` (acha o perfil, abre e diz se está logada) |
| `adspower.py fechar <perfil>` | `entrar.py --sair <perfil>` |
| `node ferramentas/shopee_evidencia.mjs …` | `python3 ferramentas/evidencia.py …` |
| `ferramentas/tela …` | igual |

---

