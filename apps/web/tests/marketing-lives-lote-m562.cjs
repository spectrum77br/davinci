// Run from apps/web: node tests/marketing-lives-lote-m562.cjs
// M-562 (Harry 06/12/2026, pedido do dono, regra 18): Marketing › Lives inclui e exclui "como na
// tabela de estoque", com a peça comum da M-550 (composables/useSelecaoLote.ts e os
// SelecaoLote*.vue). A tela de VERDADE (components/MarketingLives.vue) é compilada e montada num
// DOM do jsdom (tests/marketing-lives-montar.cjs), com as peças de verdade e um DUBLÊ do servidor
// (nenhuma rede, nenhuma live real: 7 lives gravadas de mentira e as de "TESTE" criadas pelo
// próprio teste). M-998 (17/12/2026): os cartões viraram as linhas da tabela; a seleção, a lixeira
// e o aviso do pagamento continuam iguais. Os TESTES do pedido:
//  (a) 7 linhas com caixinha; "7 lives · 0 selecionadas"; sem "+ Nova live", Editar e lixeira
//      na linha; … Atualizar | + Incluir … Selecionar todos | lixeira | contador;
//  (b) + Incluir: 2 lives com link TikTok/Shopee inexistente, Conta da plataforma, o Usuário
//      já com quem está logado (M-1034), Observação "TESTE"; aguardando/erro, sem arquivo, fora do pagamento; "9 lives";
//      pagamento igual;
//  (c) clicar numa de teste abre a edição e salva; caixinha e o "Abrir" não abrem; a que deu erro
//      tem o "Tentar de novo" dentro da janela;
//  (d) marcar as 2, esperar 1 min: seguem marcadas; "Atualizar" limpa; Selecionar todos: "9
//      lives · 9 selecionadas"; "×" na hora, sem abrir a lixeira;
//  (e) só as 2 → janela com aviso e "Apagar esta live da lista?", Excluir já ligado → Excluir:
//      "2 excluídas"; volta a 7; arquivos e pagamento iguais;
//  (f) gravada + gravando + aguardando → só a aguardando sai; as outras recusadas com motivo e
//      seguem marcadas;
//  (g) sem permissão: desligado, sem "Só administrador"; o servidor que recusa deixa todas
//      marcadas; quem tem só a permissão de Lives (sem ser administrador) consegue.
// E mais: a marcada que some na recarga sai da seleção (e a janela aberta fecha); a janela mostra
// o status de agora; acima de 1.000 a janela avisa e não liga.
const assert = require('node:assert/strict')
const { TELA, LOJAS, EU, uuid, quando, live, erro, dubleServidor, montar, texto } = require('./marketing-lives-montar.cjs')

const { fonte, descriptor } = TELA
const tpl = descriptor.template.content
const script = descriptor.scriptSetup.content

// "O pagamento por equipe": as gravadas (a base do pagamento), por conta, com o arquivo de cada uma.
const pagamento = (banco) => banco.lives.filter((l) => l.status === 'gravada')
  .map((l) => `${l.loja} · ${l.id} · ${l.arquivo} · ${l.duracao_s}`).sort()
const dataHora = (iso) => {
  if (!iso) return '—'
  const p = Object.fromEntries(new Intl.DateTimeFormat('pt-BR', { timeZone: 'America/Sao_Paulo', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }).formatToParts(new Date(iso)).map((x) => [x.type, x.value]))
  return `${p.day}/${p.month}/${p.year} ${p.hour}:${p.minute}`
}

// ═══════════════════════════════════════════════ o código (o que não precisa montar)
{
  // Nenhum texto novo cita o sistema de hoje.
  const novos = fonte.split('\n').filter((l) => /M-562|Incluir|selecao|excluir-varios|naoSai|linhaDaLive|agoraDa/.test(l)).join('\n')
  assert.doesNotMatch(novos, /bling/i)
  // Sem "+ Nova live", Editar e lixeira da linha (e sem o confirm de um por vez).
  assert.doesNotMatch(fonte, /Nova live<|aria-label="Editar"|aria-label="Apagar"|Trash2|Pencil|window\.confirm|method: 'DELETE'/)
  // A peça comum (não outra): o composable, a rota de lote e os três componentes.
  assert.match(script, /import \{ rotaDeLote, useSelecaoLote \} from '~\/composables\/useSelecaoLote'/)
  assert.match(script, /rotaDeLote<Live>\(\{ api, url: '\/api\/marketing\/lives\/excluir-varios', idDe: \(l\) => l\.id \}\)/)
  assert.match(tpl, /<SelecaoLoteBarra :selecao="selecao">/)
  assert.match(tpl, /<SelecaoLoteResultado :selecao="selecao" \/>/)
  assert.match(tpl, /<SelecaoLoteCaixa :selecao="selecao" :item="l" \/>/)
  // A peça: feminino, a permissão de hoje (sem "Só administrador"), sem detalhe, sem extras, sem
  // guardar entre páginas. M-998: a seleção é a das linhas à vista; a busca e os filtros limpam.
  const ini = script.indexOf('const selecao = useSelecaoLote')
  const bloco = script.slice(ini, script.indexOf('\n})\n', ini))
  assert.match(bloco, /itens: naTela,/)
  assert.match(bloco, /singular: 'live',\s*plural: 'lives',\s*genero: 'a',/)
  assert.match(bloco, /pode: canEdit,/)
  assert.match(bloco, /limparAo: \[\(\) => busca\.value, \(\) => JSON\.stringify\(filtros\)\],/)
  assert.doesNotMatch(bloco, /detalhe|guardarEntrePaginas|extras|podeConfirmar|dica|Só administrador|botao|verbo/)
  assert.doesNotMatch(fonte, /Só administrador/)
}

;(async () => {
  // ─────────────── (a)–(e): a tela como na produção (7 gravadas) e as 2 lives de teste
  {
    const t = montar()
    await new Promise((r) => setTimeout(r, 0))
    await require('./marketing-lives-montar.cjs').esperar()
    const pagoAntes = pagamento(t.servidor.banco)
    assert.equal(pagoAntes.length, 7)

    // (a) 7 linhas, cada uma com a caixinha (na 1ª coluna); "7 lives · 0 selecionadas".
    assert.equal(t.linhas().length, 7)
    assert.ok(t.linhas().every((c) => c.querySelector('td[data-coluna="selecao"] [data-caixa-selecao] input[data-selecionar]')), 'caixinha em toda linha, na 1ª coluna')
    assert.equal(t.contador(), '7 lives · 0 selecionadas')
    assert.equal(t.lixeira().disabled, true, 'lixeira apagada sem marcadas')
    assert.equal(t.$('[data-acao="limpar-selecao"]'), null)
    // Sem "+ Nova live", Editar e lixeira na linha; a única lixeira é a da barra.
    assert.doesNotMatch(texto(t.el), /Nova live/)
    assert.equal(t.$$('[aria-label="Editar"], [aria-label="Apagar"]').length, 0)
    assert.equal(t.$$('[data-icone="Trash2"]').length, 1)
    assert.ok(t.lixeira().querySelector('[data-icone="Trash2"]'))
    // A barra, nesta ordem: … Atualizar | + Incluir … Selecionar todos | lixeira | contador.
    const barra = t.$('[data-barra="lives"]')
    const ordem = ['[data-acao="atualizar"]', '[data-acao="incluir"]', '[data-acao="selecionar-todos"]', '[data-acao="excluir-selecionados"]', '[data-contador]']
      .map((s) => [...barra.querySelectorAll('*')].indexOf(barra.querySelector(s)))
    assert.ok(ordem.every((x, k) => x >= 0 && (k === 0 || x > ordem[k - 1])), `Atualizar | + Incluir … Selecionar todos | lixeira | contador (${ordem})`)
    assert.equal(texto(t.$('[data-acao="incluir"]')), 'Incluir')
    assert.ok(t.$('[data-acao="incluir"] [data-icone="Plus"]'), 'o "+" do Incluir')
    assert.doesNotMatch(t.$('[data-acao="incluir"]').className, /btn-primary/, '+ Incluir branco')
    assert.equal(t.$('[data-acao="incluir"]').disabled, false)

    // (b) + Incluir abre a janela de cadastro; 2 lives de teste (a Conta é obrigatória: a da plataforma).
    const criar = async (link, loja) => {
      await t.clicar('[data-acao="incluir"]')
      assert.equal(t.tituloEdicao(), 'Incluir live')
      await t.digitar(t.campo('link'), link)
      assert.equal(t.campo('conta').value, '', 'Conta "—"')
      assert.equal(t.campo('usuario').value, EU.id, 'M-1034: o Usuário já vem com quem está logado')
      await t.digitar(t.campo('observacao'), 'TESTE')
      await t.salvar()
      assert.equal(texto(t.edicao().querySelector('[data-erro-janela]')), 'Escolha a conta da live.', 'sem conta não cadastra')
      await t.digitar(t.campo('conta'), loja, 'change')
      await t.salvar()
      assert.equal(t.edicao(), null, 'a janela fechou')
    }
    await criar('https://www.tiktok.com/@zzteste-m562-inexistente/live', LOJAS[0].id)
    await criar('https://live.shopee.com.br/share?from=live&session=000000562', LOJAS[1].id)
    const criados = t.servidor.calls.filter((c) => c.url === '/api/marketing/lives' && c.method === 'POST')
    assert.deepEqual(criados.map((c) => c.body), [
      { link: 'https://www.tiktok.com/@zzteste-m562-inexistente/live', integration_id: LOJAS[0].id, observacao: 'TESTE' },
      { link: 'https://live.shopee.com.br/share?from=live&session=000000562', integration_id: LOJAS[1].id, observacao: 'TESTE' },
    ], 'só o que tem valor (sem produtos, MEGA ou números)')
    assert.equal(t.contador(), '9 lives · 0 selecionadas')
    const [tk, sp] = t.servidor.banco.lives.filter((l) => l.observacao === 'TESTE').map((l) => l.id)
    // O robô não acha a da Shopee: erro. A do TikTok segue aguardando. Nenhuma com arquivo.
    Object.assign(t.servidor.banco.lives.find((l) => l.id === sp), { status: 'erro', erro: 'a live não começou' })
    await t.clicar('[data-acao="atualizar"]')
    assert.equal(t.linha(sp).title, 'a live não começou', 'o erro no title da linha')
    assert.ok([tk, sp].every((id) => t.servidor.banco.lives.find((l) => l.id === id).arquivo === null), 'sem arquivo')
    assert.deepEqual(pagamento(t.servidor.banco), pagoAntes, 'fora do pagamento: igual')

    // (c) Clicar na de teste abre a edição e salva (só o que mudou vai).
    await t.clicar(t.celula(tk, 'conta'))
    assert.equal(t.tituloEdicao(), 'Editar live')
    assert.equal(t.campo('link').value, 'https://www.tiktok.com/@zzteste-m562-inexistente/live')
    await t.digitar(t.campo('observacao'), 'TESTE editado')
    await t.salvar()
    const patch = t.servidor.calls.filter((c) => c.method === 'PATCH')
    assert.deepEqual(patch.map((c) => [c.url, c.body]), [[`/api/marketing/lives/${tk}`, { observacao: 'TESTE editado' }]])
    assert.equal(t.edicao(), null)
    assert.ok(t.avisos.some(([k, m]) => k === 'success' && m === 'Live atualizada'))
    // A caixinha só marca; o "Abrir" (link da plataforma, ligado no Layout) não abre a edição.
    await t.clicar(t.caixa(tk))
    assert.equal(t.edicao(), null, 'a caixinha só marca')
    assert.deepEqual(t.marcadas(), [tk])
    await t.clicar(t.caixa(tk))
    await t.clicar(t.$('[data-menu-layout] [data-layout-item="link"] input'))
    assert.ok(t.celula(tk, 'link').querySelector('a[href="https://www.tiktok.com/@zzteste-m562-inexistente/live"]'))
    await t.clicar(t.celula(tk, 'link').querySelector('a'))
    assert.equal(t.edicao(), null, 'o "Abrir" não abre a edição')
    // A que deu erro: o motivo e o "Tentar de novo" dentro da janela.
    await t.clicar(t.celula(sp, 'conta'))
    assert.equal(texto(t.edicao().querySelector('[data-erro-live] span')), 'a live não começou')
    await t.clicar(t.edicao().querySelector('[data-acao="regravar"]'))
    assert.equal(t.servidor.banco.lives.find((l) => l.id === sp).status, 'aguardando', 'manda gravar de novo')
    assert.equal(t.edicao().querySelector('[data-erro-live]'), null, 'a janela segue aberta, já sem o erro')
    await t.fecharEdicao()
    // O robô tenta e dá erro de novo (a de teste segue fora do pagamento).
    Object.assign(t.servidor.banco.lives.find((l) => l.id === sp), { status: 'erro', erro: 'a live não começou' })
    // Gravada também abre a edição (o link fica travado, como hoje).
    await t.clicar(t.celula(uuid(2), 'usuario'))
    assert.equal(t.tituloEdicao(), 'Editar live')
    assert.equal(t.campo('link').disabled, true)
    await t.fecharEdicao()

    // (d) Marcar as 2 e esperar 1 min (2 recargas sozinhas): seguem marcadas.
    await t.clicar(t.caixa(tk))
    await t.clicar(t.caixa(sp))
    assert.equal(t.contador(), '9 lives · 2 selecionadas')
    const lidas = t.leituras()
    await t.tique()
    await t.tique()
    assert.equal(t.leituras(), lidas + 2, 'releu 2 vezes')
    assert.deepEqual(t.marcadas().sort(), [tk, sp].sort(), 'a recarga sozinha não desmarca')
    assert.equal(t.contador(), '9 lives · 2 selecionadas')
    // "Atualizar" limpa.
    await t.clicar('[data-acao="atualizar"]')
    assert.equal(t.contador(), '9 lives · 0 selecionadas')
    assert.deepEqual(t.marcadas(), [])
    // Selecionar todos: "9 lives · 9 selecionadas"; o × limpa na hora, sem abrir a lixeira.
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), '9 lives · 9 selecionadas')
    await t.clicar('[data-acao="limpar-selecao"]')
    assert.equal(t.contador(), '9 lives · 0 selecionadas')
    assert.equal(t.janela(), null, 'o × não abre a lixeira')
    assert.equal(t.posts().length, 0, 'nada foi ao servidor')

    // (e) Só as 2 → a janela: as 2 (status · plataforma · título · conta · início), o aviso e a
    // pergunta de antes; Excluir já ligado (sem conferência por item).
    await t.clicar(t.caixa(tk))
    await t.clicar(t.caixa(sp))
    await t.clicar(t.lixeira())
    assert.ok(t.janela(), 'a janela abriu')
    assert.equal(texto(t.naJanela('[data-texto="titulo"]')), 'Excluir selecionadas')
    assert.equal(texto(t.naJanela('[data-texto="frase"]')), 'Apagar esta live da lista?')
    assert.deepEqual(t.linhasDaJanela().sort(), [
      'Aguardando · TikTok · Live sem título ainda · Loja TikTok de mentira · —',
      'Erro · Shopee · Live sem título ainda · Loja Shopee de mentira · —',
    ], 'só as 2, como estão')
    assert.equal(t.naJanela('[data-nao-sai]'), null, 'nenhuma "não sai"')
    assert.equal(texto(t.naJanela('[data-aviso="pagamento"]')), 'Estas lives são a base do pagamento das lives gravadas. Excluir tira a live do pagamento.')
    assert.equal(t.naJanela('[data-aviso="detalhe-carregando"]'), null, 'sem "Conferindo…"')
    assert.equal(texto(t.excluir()), 'Excluir')
    assert.equal(t.excluir().disabled, false, 'Excluir já ligado')
    assert.equal(t.posts().length, 0, 'abrir a janela não chama o servidor')
    await t.clicar(t.excluir())
    assert.deepEqual(t.posts().map((c) => [...c.body.ids].sort()), [[sp, tk].sort()], 'só as 2')
    assert.equal(t.janela(), null)
    assert.equal(texto(t.$('[data-texto="resultado"]')), '2 excluídas.')
    assert.equal(t.contador(), '7 lives · 0 selecionadas', 'volta a 7')
    assert.equal(t.linhas().length, 7)
    assert.deepEqual(pagamento(t.servidor.banco), pagoAntes, 'arquivos e pagamento iguais')
    assert.equal(t.servidor.calls.filter((c) => c.method === 'DELETE').length, 0)
    t.fechar()
  }

  // ─────────────── (f) gravada + gravando + aguardando: só a aguardando sai
  {
    const servidor = dubleServidor({ lives: [live(1, 'gravada'), live(2, 'gravando'), live(3, 'aguardando', { observacao: 'TESTE' })] })
    const t = montar({ servidor })
    await require('./marketing-lives-montar.cjs').esperar()
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), '3 lives · 3 selecionadas')
    await t.clicar(t.lixeira())
    const linhas = t.linhasDaJanela()
    assert.deepEqual([...linhas].sort(), [
      `Gravada · TikTok · Live de mentira 1 · Loja TikTok de mentira · ${dataHora(quando(1))} — não sai`,
      `Gravando · TikTok · Live de mentira 2 · Loja TikTok de mentira · ${dataHora(quando(2))} — não sai`,
      'Aguardando · TikTok · Live sem título ainda · Loja TikTok de mentira · —',
    ].sort())
    assert.equal(t.excluir().disabled, false, 'Excluir liga logo (o servidor recusa as que não saem)')
    await t.clicar(t.excluir())
    assert.equal(texto(t.$('[data-texto="resultado"]')), '1 excluída; 2 recusadas:')
    assert.deepEqual(t.$$('[data-lista-recusados] li').map(texto).sort(), [
      `Gravada · TikTok · Live de mentira 1 · Loja TikTok de mentira · ${dataHora(quando(1))}: Live gravada não sai.`,
      `Gravando · TikTok · Live de mentira 2 · Loja TikTok de mentira · ${dataHora(quando(2))}: Live gravando não sai.`,
    ])
    assert.deepEqual(t.marcadas().sort(), [uuid(1), uuid(2)].sort(), 'as recusadas seguem marcadas')
    assert.equal(t.contador(), '2 lives · 2 selecionadas')
    assert.deepEqual(servidor.banco.lives.map((l) => [l.status, l.arquivo]), [['gravada', '/Users/mentira/lives/1.ts'], ['gravando', '/Users/mentira/lives/2.ts']])
    t.fechar()
  }

  // ─────────────── a recarga de 30 s: a marcada que some sai; a janela segue a live de agora
  {
    const servidor = dubleServidor({ lives: [live(1, 'gravada'), live(2, 'aguardando'), live(3, 'aguardando')] })
    const t = montar({ servidor })
    await require('./marketing-lives-montar.cjs').esperar()
    await t.clicar(t.caixa(uuid(2)))
    await t.clicar(t.caixa(uuid(3)))
    await t.clicar(t.lixeira())
    assert.equal(t.naJanela('[data-nao-sai]'), null)
    // O robô começa a gravar a 2 com a janela aberta: na recarga, a janela mostra "não sai".
    Object.assign(servidor.banco.lives.find((l) => l.id === uuid(2)), { status: 'gravando', inicio_em: quando(5) })
    await t.tique()
    assert.ok(t.janela(), 'a janela segue aberta')
    assert.ok(t.linhasDaJanela().some((x) => x.startsWith('Gravando · ') && x.endsWith('— não sai')), 'o status de agora')
    // Outra pessoa apagou a 3: na recarga ela sai da seleção e a janela fecha.
    servidor.banco.lives = servidor.banco.lives.filter((l) => l.id !== uuid(3))
    await t.tique()
    assert.equal(t.janela(), null, 'a janela fecha quando a seleção perde uma live')
    assert.deepEqual(t.marcadas(), [uuid(2)])
    assert.equal(t.contador(), '2 lives · 1 selecionada')
    assert.equal(t.posts().length, 0)
    t.fechar()
    // Trocar de aba desmonta a tela: na volta, nada marcado.
    const t2 = montar({ servidor })
    await require('./marketing-lives-montar.cjs').esperar()
    assert.equal(t2.contador(), '2 lives · 0 selecionadas')
    t2.fechar()
  }

  // ─────────────── (g) sem permissão: tudo desligado, sem "Só administrador"
  {
    const servidor = dubleServidor({ lives: [live(1, 'gravada'), live(2, 'erro', { erro: 'x' })] })
    const t = montar({ servidor, pode: { criativos: false, lives: false } })
    await require('./marketing-lives-montar.cjs').esperar()
    assert.equal(t.contador(), '2 lives · 0 selecionadas')
    const incluir = t.$('[data-acao="incluir"]')
    assert.equal(incluir.disabled, true, '+ Incluir desligado')
    assert.equal(incluir.title, 'Sem permissão')
    assert.ok(t.linhas().every((c) => c.querySelector('input[data-selecionar]').disabled), 'caixinhas desligadas')
    assert.equal(t.$('[data-acao="selecionar-todos"]').disabled, true)
    assert.equal(t.lixeira().disabled, true)
    assert.equal(t.lixeira().title, 'Sem permissão')
    assert.doesNotMatch(t.el.innerHTML, /Só administrador/)
    await t.clicar(t.celula(uuid(1), 'conta'))
    assert.equal(t.edicao(), null, 'o clique que edita, desligado')
    assert.equal(t.linha(uuid(1)).getAttribute('tabindex'), null)
    assert.doesNotMatch(t.linha(uuid(1)).className, /cursor-pointer/)
    await t.clicar(t.caixa(uuid(2)))
    assert.deepEqual(t.marcadas(), [])
    assert.equal(t.posts().length, 0)
    t.fechar()
  }

  // ─────────────── (g) o servidor que recusa (403): todas seguem marcadas, com o motivo
  {
    const servidor = dubleServidor({
      lives: [live(1, 'aguardando'), live(2, 'erro')],
      recusarLote: erro(403, { code: 'forbidden', resource: 'marketing_lives', action: 'edit' }),
    })
    const t = montar({ servidor })
    await require('./marketing-lives-montar.cjs').esperar()
    await t.clicar('[data-acao="selecionar-todos"]')
    await t.clicar(t.lixeira())
    await t.clicar(t.excluir())
    assert.equal(texto(t.$('[data-texto="resultado"]')), '0 excluídas; 2 recusadas:')
    assert.ok(t.$$('[data-lista-recusados] li').every((li) => texto(li).endsWith(': Sem permissão.')))
    assert.equal(t.contador(), '2 lives · 2 selecionadas')
    assert.equal(servidor.banco.lives.length, 2)
    t.fechar()
  }

  // ─────────────── (g) a equipe só com a permissão de Lives (sem ser administrador) consegue
  {
    const servidor = dubleServidor({ lives: [live(1, 'gravada'), live(2, 'aguardando', { observacao: 'TESTE' })] })
    const t = montar({ servidor, pode: { criativos: false, lives: true } })
    await require('./marketing-lives-montar.cjs').esperar()
    assert.equal(t.$('[data-acao="incluir"]').disabled, false)
    await t.clicar(t.celula(uuid(2), 'conta'))
    assert.equal(t.tituloEdicao(), 'Editar live', 'a linha abre')
    await t.fecharEdicao()
    await t.clicar(t.caixa(uuid(2)))
    await t.clicar(t.lixeira())
    await t.clicar(t.excluir())
    assert.equal(texto(t.$('[data-texto="resultado"]')), '1 excluída.')
    assert.equal(t.contador(), '1 live · 0 selecionadas')
    t.fechar()
  }

  // ─────────────── acima de 1.000: a janela avisa e não liga; nada vai ao servidor
  {
    const servidor = dubleServidor({ lives: Array.from({ length: 1001 }, (_, i) => live(i + 1, 'aguardando')) })
    const t = montar({ servidor })
    await require('./marketing-lives-montar.cjs').esperar()
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), '1.001 lives · 1.001 selecionadas')
    await t.clicar(t.lixeira())
    assert.equal(texto(t.naJanela('[data-aviso="limite"]')), 'Mais de 1.000 de uma vez. Marque menos e tente de novo.')
    assert.equal(t.excluir().disabled, true)
    await t.clicar(t.excluir())
    assert.equal(t.posts().length, 0)
    t.fechar()
  }

  console.log('marketing-lives-lote-m562: ok')
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
