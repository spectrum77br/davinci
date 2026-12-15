// Run from apps/web: node tests/marcas-sites-m874.cjs
// M-874 (Harry 14/12/2026): Cadastros › Marcas x sites › Editar marca — um campo Domínio só (sai o segundo) e a
// lixeira em todos os e-mails, também na caixa SAC e na Admin. A página DE VERDADE (pages/marcas.vue) e a
// janela do e-mail (components/MarcaAssinaturaJanela.vue), montadas como em tests/marcas-sites-m857.cjs, com o
// servidor de mentira no jeito da M-874 (a caixa que sai da lista sai da marca). Só dados FALSOS. Trava os
// CONFERIR do pedido:
//  - uranyx: um campo Domínio "uranyx.com; uranyx.com.br", sem o segundo; incluir "uranyx.net" e salvar: a
//    coluna mostra 3; tirar de novo: 2; o Salvar manda só `dominios` (separa por ; , ou espaço, minúsculo,
//    sem repetir) e nunca dominio_br/dominio; Nova marca manda `dominios`;
//  - lixeira em adm@, admin@ (caixa Admin), sac@uranyx.com e sac@uranyx.com.br (caixa SAC);
//  - a lixeira da caixa: o aviso laranja (11px) com a frase do pedido e "desfazer"; cancelar não grava nada;
//    salvar tira a caixa (o servidor apaga) e a coluna muda; o e-mail do SAC das redes tem a frase dele;
//  - o Salvar manda a lista do servidor DE AGORA com o que a pessoa mudou (o que outra pessoa pôs não sai);
//    o "+ Incluir caixa" da janela também; a janela do e-mail tirado fecha.
const assert = require('node:assert/strict')
const { montar, CAIXAS, texto, recusa, TUDO, PAGINA } = require('./marcas-sites-m857.cjs')

// A uranyx como a produção (dados de mentira no mesmo formato): 4 e-mails, a caixa SAC e a Admin.
async function comUranyx(opcoes) {
  const t = await montar(opcoes)
  const u = t.srv.marcas.find((m) => m.id === 'm-uranyx')
  Object.assign(u, {
    emails: ['adm@uranyx.com.br', 'admin@uranyx.com.br', 'sac@uranyx.com', 'sac@uranyx.com.br'],
    dominios: ['uranyx.com.br', 'uranyx.com'],
    sac_email: 'sac@uranyx.com.br',
  })
  const c = t.srv.marcas.find((m) => m.id === 'm-charlots')
  // A charlots: o SAC das redes é um endereço (sac@poofy) e a caixa de envio é outro.
  Object.assign(c, { emails: ['adm@charlots.test', 'sac@charlots.test', 'sac@poofy.test'], sac_email: 'sac@poofy.test' })
  CAIXAS['m-charlots'] = { sac: 'sac@charlots.test', admin: null }
  await t.clicar('[data-acao="atualizar"]')
  return t
}
const salvar = (t) => t.clicar([...t.el.querySelectorAll('button')].find((b) => texto(b) === 'Salvar'))
const cancelar = (t) => t.clicar([...t.el.querySelectorAll('button')].find((b) => texto(b) === 'cancelar'))
const lista = (t) => [...t.$('[data-campo="emails"]').querySelectorAll('div[data-email]:not([data-aviso])')]
const lixeira = (t, email) => t.$('[data-campo="emails"]').querySelector(`div[data-email="${email}"] [data-acao="tirar-email"]`)
const avisos = (t) => [...t.el.querySelectorAll('[data-aviso="caixa-tirada"]')]
const abrir = (t, nome) => t.clicar(t.linha(nome).querySelector('td[data-coluna="nome"]'))
const coluna = (t, nome, c) => [...t.celula(nome, c).querySelectorAll(c === 'emails' ? '[data-email]' : 'div')].map(texto)

;(async () => {
  // ═══════════════════════════════════════════ 1) o campo Domínio
  {
    const t = await comUranyx()
    await abrir(t, 'uranyx')
    const rotulos = [...t.$('[data-campo="dominios"]').closest('.grid').querySelectorAll('label')].map(texto)
    assert.deepEqual(rotulos.slice(-4), ['Login', 'Dono do domínio', 'Domínio', 'Validade do domínio'], 'um Domínio só, ao lado da Validade')
    assert.ok(!rotulos.includes('Domínio .br'))
    const dom = t.$('[data-campo="dominios"]')
    assert.equal(dom.value, 'uranyx.com; uranyx.com.br', 'a lista inteira, A–Z, com "; "')
    assert.equal(dom.getAttribute('placeholder'), 'marca.com.br; marca.com')
    // incluir uranyx.net: a coluna mostra 3
    await t.digitar(dom, 'uranyx.com; uranyx.com.br; uranyx.net')
    let n = t.srv.chamadas.length
    await salvar(t)
    assert.deepEqual(t.novas(n), [['PATCH', '/api/marcas/m-uranyx', { nome: 'uranyx', usuario: null, email: 'assessoriaempresa@uranyx.test', dono_dominio: null, dominio_validade: null, dominios: ['uranyx.com', 'uranyx.com.br', 'uranyx.net'], ativo: true }]], 'só `dominios`, nunca dominio_br/dominio; a lista de e-mails não mudou: não vai')
    assert.deepEqual(coluna(t, 'uranyx', 'dominios'), ['uranyx.com', 'uranyx.com.br', 'uranyx.net'])
    // tirar de novo: 2. Vírgula, espaço, maiúscula e repetido valem.
    await abrir(t, 'uranyx')
    assert.equal(t.$('[data-campo="dominios"]').value, 'uranyx.com; uranyx.com.br; uranyx.net')
    await t.digitar(t.$('[data-campo="dominios"]'), ' Uranyx.com.br,uranyx.com  uranyx.com ')
    n = t.srv.chamadas.length
    await salvar(t)
    assert.deepEqual(t.novas(n)[0][2].dominios, ['uranyx.com', 'uranyx.com.br'])
    assert.deepEqual(coluna(t, 'uranyx', 'dominios'), ['uranyx.com', 'uranyx.com.br'])
    // sem mudar (só a ordem): não vai
    await abrir(t, 'uranyx')
    await t.digitar(t.$('[data-campo="dominios"]'), 'uranyx.com.br; uranyx.com')
    n = t.srv.chamadas.length
    await salvar(t)
    assert.ok(!('dominios' in t.novas(n)[0][2]), 'a mesma lista não vai')
    // apagar tudo: lista vazia
    await abrir(t, 'locagil')
    await t.digitar(t.$('[data-campo="dominios"]'), 'locagil.test')
    await salvar(t)
    await abrir(t, 'locagil')
    await t.digitar(t.$('[data-campo="dominios"]'), '')
    n = t.srv.chamadas.length
    await salvar(t)
    assert.deepEqual(t.novas(n)[0][2].dominios, [])
    assert.equal(texto(t.celula('locagil', 'dominios')), '—')
    // a busca acha pelo domínio da lista
    await t.digitar(t.$('input[placeholder="buscar marca, domínio"]'), 'uranyx.com.br')
    assert.deepEqual([...t.el.querySelectorAll('tr[data-marca]')].map((r) => r.dataset.marca), ['uranyx'], 'a busca acha pelo domínio')
    t.app.unmount()
  }
  {
    // A trava (M-874): o que não é domínio de marca para o Salvar com a frase, sem gravar nada e sem
    // apagar o que a pessoa digitou; a mesma limpeza da leitura dos e-mails (https://, www., caminho).
    const t = await comUranyx()
    const erro = () => texto([...t.el.querySelectorAll('div')].find((d) => /^erro:/.test(texto(d)) && d.children.length === 0))
    const casos = [
      ['.com.br', 'Domínio inválido: .com.br'],
      ['uranyx .com.br', 'Domínio inválido: uranyx'],
      ['uranyx. com.br', 'Domínio inválido: uranyx.'],
      ['uranyx.com; com.br', 'Domínio inválido: com.br'],
      ['semponto', 'Domínio inválido: semponto'],
      ['a..com', 'Domínio inválido: a..com'],
      ['uranyx_loja.com.br', 'Domínio inválido: uranyx_loja.com.br'],
    ]
    await abrir(t, 'uranyx')
    for (const [digitado, frase] of casos) {
      await t.digitar(t.$('[data-campo="dominios"]'), digitado)
      const n = t.srv.chamadas.length
      await salvar(t)
      assert.deepEqual(t.novas(n), [], `${digitado}: nada vai ao servidor`)
      assert.equal(erro(), `erro: ${frase}`, digitado)
      assert.equal(t.$('[data-campo="dominios"]').value, digitado, 'o campo fica como a pessoa digitou')
    }
    // limpo como a leitura dos e-mails: grava "uranyx.net"
    await t.digitar(t.$('[data-campo="dominios"]'), 'https://www.Uranyx.net/loja; uranyx.com; uranyx.com.br')
    let n = t.srv.chamadas.length
    await salvar(t)
    assert.deepEqual(t.novas(n)[0][2].dominios, ['uranyx.com', 'uranyx.com.br', 'uranyx.net'])
    assert.equal(t.$('[data-campo="dominios"]'), null, 'gravou e fechou')
    // a recusa do servidor (a mesma regra lá): a frase dele, sem o nome do campo
    await abrir(t, 'uranyx')
    t.srv.recusas['PATCH /api/marcas/m-uranyx'] = recusa(422, [{ loc: ['body', 'dominios'], msg: 'Value error, Domínio inválido: x.gov.br', type: 'value_error' }])
    await t.digitar(t.$('[data-campo="dominios"]'), 'uranyx.com; x.gov.br')
    await salvar(t)
    assert.equal(erro(), 'erro: Domínio inválido: x.gov.br')
    assert.equal(t.$('[data-campo="dominios"]').value, 'uranyx.com; x.gov.br')
    t.app.unmount()
  }
  {
    // Nova marca: o campo Domínio vai como `dominios`.
    const t = await comUranyx()
    await t.clicar('[data-acao="incluir"]')
    await t.digitar([...t.el.querySelectorAll('label')].find((l) => texto(l).startsWith('Nome')).parentElement.querySelector('input'), 'Teste 874')
    await t.digitar(t.$('[data-campo="dominios"]'), 'teste874.com.br; teste874.com')
    const n = t.srv.chamadas.length
    await t.clicar([...t.el.querySelectorAll('button')].find((b) => texto(b) === 'Criar'))
    const [post] = t.novas(n)
    assert.deepEqual([post[0], post[1]], ['POST', '/api/marcas'])
    assert.deepEqual(post[2].dominios, ['teste874.com', 'teste874.com.br'])
    assert.ok(!('dominio' in post[2]) && !('dominio_br' in post[2]))
    assert.deepEqual(coluna(t, 'Teste 874', 'dominios'), ['teste874.com', 'teste874.com.br'])
    t.app.unmount()
  }

  // ═══════════════════════════════════════════ 2) a lixeira em todos e o aviso laranja
  {
    const t = await comUranyx()
    await abrir(t, 'uranyx')
    assert.deepEqual(lista(t).map((x) => x.dataset.email), ['adm@uranyx.com.br', 'admin@uranyx.com.br', 'sac@uranyx.com', 'sac@uranyx.com.br'])
    assert.deepEqual(lista(t).map((x) => !!x.querySelector('[data-acao="tirar-email"]')), [true, true, true, true], 'lixeira em todos')
    assert.deepEqual(lista(t).map((x) => texto(x.querySelector('.text-muted-foreground'))), ['', 'caixa Admin', '', 'caixa SAC'])
    // a lixeira da caixa SAC: a linha sai e o aviso aparece
    await t.clicar(lixeira(t, 'sac@uranyx.com.br'))
    assert.deepEqual(lista(t).map((x) => x.dataset.email), ['adm@uranyx.com.br', 'admin@uranyx.com.br', 'sac@uranyx.com'])
    assert.equal(avisos(t).length, 1)
    const [a] = avisos(t)
    assert.equal(texto(a.querySelector('p')), 'sac@uranyx.com.br é a caixa SAC (de onde saem os e-mails da marca). Ao salvar, a marca fica sem caixa SAC · desfazer')
    assert.equal(texto(a.querySelectorAll('p')[1]), 'É também o e-mail do SAC das redes: fica vazio na Marcas x redes sociais (login das redes sem e-mail próprio, resposta e assinatura dos e-mails da marca, legendas).', 'é também o SAC das redes')
    assert.match(a.className, /text-\[11px\] text-amber-600/, 'laranja, 11px')
    // desfazer: volta
    await t.clicar(a.querySelector('[data-acao="desfazer-caixa"]'))
    assert.equal(avisos(t).length, 0)
    assert.equal(lista(t).length, 4)
    // tirar de novo e cancelar: nada grava, a caixa fica
    await t.clicar(lixeira(t, 'sac@uranyx.com.br'))
    let n = t.srv.chamadas.length
    await cancelar(t)
    assert.deepEqual(t.novas(n), [], 'cancelar não grava')
    assert.equal(CAIXAS['m-uranyx'].sac, 'sac@uranyx.com.br')
    assert.deepEqual(coluna(t, 'uranyx', 'emails'), ['adm@uranyx.com.br', 'admin@uranyx.com.br', 'sac@uranyx.com', 'sac@uranyx.com.br'])
    // reabrir: começa sem aviso
    await abrir(t, 'uranyx')
    assert.equal(avisos(t).length, 0)
    assert.equal(lista(t).length, 4)
    // a caixa Admin: a frase com "caixa Admin"; salvar tira a caixa
    await t.clicar(lixeira(t, 'admin@uranyx.com.br'))
    assert.equal(texto(avisos(t)[0].querySelector('p')), 'admin@uranyx.com.br é a caixa Admin (de onde saem os e-mails da marca). Ao salvar, a marca fica sem caixa Admin · desfazer')
    assert.equal(avisos(t)[0].querySelectorAll('p').length, 1)
    // os e-mails comuns saem sem aviso
    await t.clicar(lixeira(t, 'sac@uranyx.com'))
    assert.equal(avisos(t).length, 1)
    n = t.srv.chamadas.length
    await salvar(t)
    const feitas = t.novas(n)
    assert.deepEqual(feitas.slice(0, 2), [
      ['GET', '/api/marcas/m-uranyx'],
      ['PATCH', '/api/marcas/m-uranyx', { nome: 'uranyx', usuario: null, email: 'assessoriaempresa@uranyx.test', dono_dominio: null, dominio_validade: null, ativo: true, emails: ['adm@uranyx.com.br', 'sac@uranyx.com.br'] }],
    ])
    assert.equal(CAIXAS['m-uranyx'].admin, null, 'a caixa Admin saiu da marca')
    assert.equal(CAIXAS['m-uranyx'].sac, 'sac@uranyx.com.br', 'a SAC fica')
    assert.deepEqual(coluna(t, 'uranyx', 'emails'), ['adm@uranyx.com.br', 'sac@uranyx.com.br'])
    assert.equal(t.modalAberto(), false)
    t.app.unmount()
  }
  {
    // O e-mail do SAC das redes que não é caixa de envio (a charlots de hoje): a frase dele.
    const t = await comUranyx()
    await abrir(t, 'charlots')
    assert.deepEqual(lista(t).map((x) => texto(x.querySelector('.text-muted-foreground'))), ['', 'caixa SAC', 'caixa SAC'])
    await t.clicar(lixeira(t, 'sac@poofy.test'))
    assert.equal(texto(avisos(t)[0].querySelector('p')), 'sac@poofy.test é o e-mail do SAC das redes. Ao salvar, ele fica vazio na Marcas x redes sociais (login das redes sem e-mail próprio, resposta e assinatura dos e-mails da marca, legendas) · desfazer')
    await t.clicar(lixeira(t, 'sac@charlots.test'))
    assert.deepEqual(avisos(t).map((a) => a.dataset.email), ['sac@charlots.test', 'sac@poofy.test'], 'um aviso por caixa, A–Z')
    assert.equal(avisos(t)[0].querySelectorAll('p').length, 1, 'a caixa de envio que não é o SAC das redes: sem a 2ª linha')
    await salvar(t)
    assert.equal(CAIXAS['m-charlots'].sac, null)
    assert.equal(t.srv.marcas.find((m) => m.id === 'm-charlots').sac_email, null)
    assert.deepEqual(coluna(t, 'charlots', 'emails'), ['adm@charlots.test'])
    t.app.unmount()
  }
  {
    // Quem só vê marca: sem lixeira (a janela nem abre pela linha).
    const t = await comUranyx({ perms: { marcas: { view: true } } })
    await abrir(t, 'uranyx')
    assert.equal(t.modalAberto(), false)
    t.app.unmount()
  }

  // ═══════════════════════════════════════════ 3) a lista DE AGORA (outra pessoa mexeu com a janela aberta)
  {
    const t = await comUranyx()
    await abrir(t, 'uranyx')
    // Enquanto a janela está aberta, alguém inclui uma caixa Admin nova pela janela do e-mail.
    const u = t.srv.marcas.find((m) => m.id === 'm-uranyx')
    u.emails = [...u.emails, 'diretoria@uranyx.com.br']
    CAIXAS['m-uranyx'].admin = 'diretoria@uranyx.com.br'
    await t.clicar(lixeira(t, 'adm@uranyx.com.br'))
    await salvar(t)
    const patch = t.srv.chamadas.filter(([m]) => m === 'PATCH').at(-1)
    assert.deepEqual(patch[2].emails, ['admin@uranyx.com.br', 'diretoria@uranyx.com.br', 'sac@uranyx.com', 'sac@uranyx.com.br'], 'o que a pessoa não viu fica')
    assert.equal(CAIXAS['m-uranyx'].admin, 'diretoria@uranyx.com.br', 'a caixa nova não saiu')
    t.app.unmount()
  }
  {
    // Um e-mail tirado SEM aviso vira caixa enquanto a janela está aberta: o Salvar para, o aviso
    // laranja aparece, e só o 2º Salvar (já com o aviso à vista) tira a caixa.
    const t = await comUranyx()
    await abrir(t, 'uranyx')
    await t.clicar(lixeira(t, 'adm@uranyx.com.br'))
    assert.equal(avisos(t).length, 0, 'adm@ não era caixa: sem aviso')
    CAIXAS['m-uranyx'].admin = 'adm@uranyx.com.br'
    let n = t.srv.chamadas.length
    await salvar(t)
    assert.deepEqual(t.novas(n).map(([m]) => m), ['GET'], 'releu e parou: nada gravado')
    assert.ok(t.el.textContent.includes('A marca mudou enquanto a janela estava aberta: confira o aviso e salve de novo.'))
    assert.equal(texto(avisos(t)[0].querySelector('p')), 'adm@uranyx.com.br é a caixa Admin (de onde saem os e-mails da marca). Ao salvar, a marca fica sem caixa Admin · desfazer')
    assert.equal(texto(lista(t).find((d) => d.dataset.email === 'admin@uranyx.com.br')), 'admin@uranyx.com.br', 'a etiqueta "caixa Admin" segue o servidor de agora')
    n = t.srv.chamadas.length
    await salvar(t)
    assert.deepEqual(t.novas(n).map(([m]) => m), ['GET', 'PATCH'])
    assert.equal(CAIXAS['m-uranyx'].admin, null, 'agora sim: a caixa saiu')
    t.app.unmount()
  }
  {
    // O "+ Incluir caixa" da janela do e-mail: a lista relida + a nova.
    const t = await comUranyx({ perms: { marcas: TUDO } })
    await t.clicar(t.celula('uranyx', 'emails').querySelector('[data-email="adm@uranyx.com.br"]'))
    await t.clicar(t.jan().querySelector('[data-acao="editar"]'))
    const u = t.srv.marcas.find((m) => m.id === 'm-uranyx')
    u.emails = [...u.emails, 'diretoria@uranyx.com.br']
    const ed = () => t.jan().querySelector('[data-editar]')
    await t.clicar(ed().querySelector('[data-acao="incluir-caixa"]'))
    await t.digitar(ed().querySelector('[data-campo="caixa-nova"]'), 'vendas@uranyx.com.br')
    const n = t.srv.chamadas.length
    await t.clicar(ed().querySelector('[data-acao="salvar"]'))
    const [ler, patch] = t.novas(n)
    assert.deepEqual(ler, ['GET', '/api/marcas/m-uranyx'])
    assert.deepEqual(patch[2].emails, ['adm@uranyx.com.br', 'admin@uranyx.com.br', 'sac@uranyx.com', 'sac@uranyx.com.br', 'diretoria@uranyx.com.br', 'vendas@uranyx.com.br'])
    t.app.unmount()
  }
  {
    // A janela do e-mail aberta e o Editar marca tira esse e-mail: a janela fecha; outro e-mail: ela fica.
    const t = await comUranyx()
    await t.clicar(t.celula('uranyx', 'emails').querySelector('[data-email="admin@uranyx.com.br"]'))
    assert.ok(t.jan())
    await abrir(t, 'uranyx')
    await t.clicar(lixeira(t, 'sac@uranyx.com'))
    await salvar(t)
    assert.equal(texto(t.jan().querySelector('[data-janela-titulo]')), 'admin@uranyx.com.br', 'outro e-mail saiu: a janela fica')
    await abrir(t, 'uranyx')
    await t.clicar(lixeira(t, 'admin@uranyx.com.br'))
    await salvar(t)
    assert.equal(t.jan(), null, 'o e-mail dela saiu: fecha')
    t.app.unmount()
  }

  // ═══════════════════════════════════════════ 4) o código
  {
    assert.doesNotMatch(PAGINA.tpl, /form\.dominio_br|form\.dominio"/, 'o Editar não usa as colunas antigas')
    assert.doesNotMatch(PAGINA.fonte, /emailProtegido/, 'nenhum e-mail sem lixeira')
    assert.doesNotMatch(PAGINA.fonte, /\bdominio_br: t\(|[^_]dominio: t\(/, 'o corpo nunca manda dominio_br/dominio')
  }

  console.log('marcas-sites-m874: ok')
  process.exit(0)
})().catch((e) => { console.error(e); process.exit(1) })
