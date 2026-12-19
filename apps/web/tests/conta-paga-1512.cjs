// Run from apps/web: node tests/conta-paga-1512.cjs
// 15/12/2026 (Eduardo): "em contas a pagar não está aparecendo o pix … depois que for feito o pix, como é que
// damos baixa?" A aba Pagar de verdade (ContasTabela, ContaPagoJanela e CopiarTexto) num navegador simulado, com uma
// API de mentira que guarda o estado. Trava:
//  - a coluna PIX / conta com o copiar (que não abre a edição) e o motivo do reembolso embaixo da Observação;
//  - Em aberto | Pagas | Todas: abre em Em aberto, com a contagem; a Receber não tem nada disso;
//  - o botão Pago: abre a janela com para quem, quanto, o PIX e o motivo; grava uma vez só, mesmo com dois cliques;
//    a conta sai de Em aberto, com o aviso e o Desfazer; a paga não abre a edição;
//  - outra pessoa pagou antes, a resposta se perdeu ou a leitura chegou atrasada: a tela mostra o que está gravado;
//  - quem não é administrador não dá baixa; a janela de excluir avisa que a paga não sai.
// M-1102 (18/12/2026): a Observação virou "Histórico"; o Em aberto | Pagas | Todas é o Estado (data-estado) e vale
// também na Receber (Em aberto | Recebidas | Todas, sem o Pago).
// Só dados FALSOS; nenhuma rede.
const assert = require('node:assert/strict')
const { JSDOM } = require('jsdom')
const dom = new JSDOM('<!doctype html><body></body>', { url: 'https://teste.local/' })
for (const k of ['window', 'document', 'Node', 'Element', 'HTMLElement', 'SVGElement', 'Event', 'MouseEvent', 'KeyboardEvent', 'localStorage']) globalThis[k] = k === 'window' ? dom.window : dom.window[k]
Object.defineProperty(globalThis, 'navigator', { value: dom.window.navigator, configurable: true })
const Vue = require('vue')
const { parse, compileScript } = require('vue/compiler-sfc')
const { ler, transpile, pecaDaOrdem } = require('./topo-cadastros.cjs')

const carregarLib = (arquivo, deps = {}) => {
  const m = {}
  new Function('exports', 'require', transpile(ler(arquivo)))(m, (n) => deps[n] ?? require(n))
  return m
}
const filtrosLib = carregarLib('lib/importacaoFiltros.ts')
const imobLib = carregarLib('lib/imobilizado.ts')
const xlsxLib = carregarLib('lib/planilhaXlsx.ts')
const lib = carregarLib('lib/financeiroContas.ts', { '~/lib/imobilizado': imobLib, '~/lib/importacaoFiltros': filtrosLib, '~/lib/planilhaXlsx': xlsxLib })
const pecaLote = carregarLib('composables/useSelecaoLote.ts')

const HOJE = imobLib.hojeIso ? imobLib.hojeIso() : lib.hojeIso?.()
const PIX = { forma: 'pix', chave_pix: 'cliente@exemplo.com', banco: null, agencia: null, conta: null, documento: '52998224725' }
const BANCO = { forma: 'transferencia', chave_pix: null, banco: 'Banco X', agencia: '0001', conta: '12345-6', documento: null }
// M-1120 (19/12/2026): a conta a pagar só se paga com Empresa, Categoria e Centro de custo; aqui elas nascem com os
// três (o que falta tem o teste próprio: financeiro-contas-m1120.cjs).
const conta = (id, mais = {}) => ({
  id, tipo: 'pagar', centro_custo_id: 'cc1', centro_custo: 'centro falso', agente_id: id, agente: `Fornecedor ${id}`, observacao: null, emissao: null, vencimento: '2026-12-18',
  valor: '50.00', parcela: '—', parcela_tipo: 'so_conta', parcela_numero: null, parcela_total: null, frequencia: null, grupo_id: null, origem: null,
  company_id: 'e1', empresa: 'empresa falsa', categoria_id: 'k1', categoria: 'categoria falsa',
  pagamento: null, motivo: null, pago_em: null, pago_por: null, created_at: '', updated_at: '', ...mais,
})
const CONTAS = () => [
  conta('r1', { agente: 'Cliente Exemplo', valor: '91.20', observacao: 'Reembolso Manutenção · pedido 261024E8WWBNPK', motivo: 'cliente devolveu o frete\ncombinado por mensagem', pagamento: PIX, origem: 'reembolso' }),
  conta('b1', { agente: 'Oficina', pagamento: BANCO }),
  conta('s1', { agente: 'Sem dados' }),
  conta('p1', { agente: 'Já paga', pago_em: '2026-12-01', pago_por: 'Harry Teste', pagamento: { ...PIX, chave_pix: '529.982.247-25' } }),
]

// ─────────────── as funções
{
  assert.equal(lib.rotuloDoPagamento(PIX), 'PIX')
  assert.equal(lib.rotuloDoPagamento({ ...PIX, chave_pix: '529.982.247-25' }), 'PIX (CPF)', 'a chave é o CPF do cadastro')
  assert.equal(lib.rotuloDoPagamento({ ...PIX, chave_pix: '11987654321' }), 'PIX', '11 números que não são o CPF: pode ser celular')
  assert.equal(lib.rotuloDoPagamento({ ...PIX, chave_pix: '11222333000181', documento: '11.222.333/0001-81' }), 'PIX (CNPJ)')
  assert.equal(lib.rotuloDoPagamento({ ...PIX, chave_pix: '', documento: '' }), 'PIX')
  assert.equal(lib.rotuloDoPagamento(BANCO), 'Transferência')
  assert.equal(lib.textoDoPagamento(BANCO), 'Banco X · Ag. 0001 · Conta 12345-6')
  assert.equal(lib.textoDoPagamento(null), '')
  const [r1, , , p1] = CONTAS()
  for (const busca of ['cliente@exemplo', 'devolveu o FRETE', '91,20', 'mensagem']) assert.equal(lib.passaBuscaConta(r1, busca), true, busca)
  assert.equal(lib.passaBuscaConta(p1, '01/12/2026'), true, 'acha pelo dia do pagamento')
  const ex = lib.linhasExcel([r1, p1], lib.colunasDa('pagar'))
  const col = (nome) => ex[0].indexOf(nome)
  assert.equal(ex[1][col('PIX / conta')], 'cliente@exemplo.com')
  assert.equal(ex[1][col('Histórico')], 'Reembolso Manutenção · pedido 261024E8WWBNPK\ncliente devolveu o frete\ncombinado por mensagem')
  assert.equal(ex[1][col('Pago')], null)
  assert.deepEqual(ex[2][col('Pago')], { data: '2026-12-01' })
  assert.deepEqual(lib.opcoesDaColuna(CONTAS(), 'pago').map((o) => o.rotulo), ['01/12/2026', '(em branco)'])
  assert.match(lib.avisoLibera([r1]), /reembolsos .*Se esta já foi paga, não exclua .*clique em Pago/)
  assert.match(lib.avisoLibera([{ ...r1, origem: 'comissao' }]), /os meses da Comissão .*Se esta já foi paga, não exclua/)
  assert.equal(lib.avisoPagas([r1]), '')
  assert.match(lib.avisoPagas([r1, p1]), /^1 conta já foi paga e não será excluída/)
  assert.match(lib.avisoPagas([p1, p1]), /^2 contas já foram pagas/)
}

// ─────────────── os componentes
const icones = new Proxy({}, { get: (_, nome) => ({ render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
const caixa = { inheritAttrs: false, setup: (_, { slots }) => () => Vue.h('span', slots.default?.()) }
const reka = { PopoverRoot: caixa, PopoverTrigger: caixa, PopoverPortal: caixa, PopoverContent: { setup: () => () => null } }
const montar = (nome, globais, requerer) => {
  const { descriptor, errors } = parse(ler(`components/${nome}.vue`), { filename: `${nome}.vue` })
  assert.deepEqual(errors, [])
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...Object.keys(globais), transpile(compileScript(descriptor, { id: nome, inlineTemplate: true }).content))(requerer, mod, mod.exports, ...Object.values(globais))
  return mod.exports.default
}
const requerer = (n) => {
  const achado = { vue: Vue, 'lucide-vue-next': icones, 'reka-ui': reka, '~/composables/useSelecaoLote': pecaLote, '~/lib/importacaoFiltros': filtrosLib, '~/lib/planilhaXlsx': xlsxLib, '~/lib/financeiroContas': lib }[n]
  if (n === '~/composables/useOrdemColunas') return pecaDaOrdem()
  if (!achado) throw new Error(`import inesperado: ${n}`)
  return achado
}
const assentar = async () => { for (let i = 0; i < 12; i++) await new Promise((r) => setImmediate(r)) }
const erroHttp = (status, mensagem) => Object.assign(new Error('fetch'), { status, data: { detail: { code: 'x', mensagem } } })

async function tela({ tipo = 'pagar', admin = true, permissoes = {}, contas = CONTAS() } = {}) {
  const banco = { contas, chamadas: [], segurar: null, falha: null, gravaEFalha: false, leituraPresa: null }
  const api = async (url, { method = 'GET', body } = {}) => {
    banco.chamadas.push([method, url, ...(body ? [body] : [])])
    const base = `/api/financeiro/contas/${tipo}`
    if (method === 'GET' && url === base) {
      const lida = structuredClone(banco.contas)
      if (banco.leituraPresa) { const p = banco.leituraPresa; banco.leituraPresa = null; await p }
      return lida
    }
    const m = url.match(/\/contas\/pagar\/([^/]+)\/pago$/)
    if (m) {
      if (banco.segurar) await banco.segurar
      if (banco.falha) { const e = banco.falha; banco.falha = null; throw e }
      const c = banco.contas.find((x) => x.id === m[1])
      if (!c) throw erroHttp(404, 'Conta não encontrada.')
      if (method === 'POST') {
        if (c.pago_em) throw erroHttp(409, `Esta conta já foi paga em ${lib.dataBr(c.pago_em)} por ${c.pago_por}. Não pague de novo.`)
        if (JSON.stringify(body.visto) !== JSON.stringify(lib.vistoDa(c))) throw erroHttp(409, 'Esta conta mudou enquanto a janela estava aberta: confira o valor e o PIX.')
        Object.assign(c, { pago_em: body.pago_em, pago_por: 'Eu Teste' })
      } else {
        if (!c.pago_em) throw erroHttp(409, 'Esta conta já está em aberto: atualize a lista.')
        Object.assign(c, { pago_em: null, pago_por: null })
      }
      if (banco.gravaEFalha) { banco.gravaEFalha = false; throw new Error('fetch failed') }
      return structuredClone(c)
    }
    return []
  }
  // M-974: Pagar/Receber pelas caixinhas do grupo (o administrador sempre pode).
  const globais = { useApi: () => ({ api }), useIsAdmin: () => Vue.ref(admin), useCan: (r, a) => Vue.computed(() => admin || permissoes[r]?.[a] === true) }
  document.body.innerHTML = '<div id="app"></div>'
  const app = Vue.createApp(montar('ContasTabela', globais, requerer), { tipo })
  for (const n of ['SelecaoLoteBarra', 'SelecaoLoteCaixa', 'SelecaoLoteResultado', 'LayoutColunasMenu', 'CopiarTexto', 'ContaPagoJanela']) app.component(n, montar(n, globais, requerer))
  app.component('NuxtLink', { props: ['to'], setup: (p, { slots }) => () => Vue.h('a', { href: p.to }, slots.default?.()) })
  app.config.warnHandler = (msg) => { throw new Error(`aviso do Vue: ${msg}`) }
  app.mount('#app')
  await assentar()
  const $ = (s) => document.querySelector(s)
  const ids = () => [...document.querySelectorAll('tr[data-conta]')].map((l) => l.dataset.conta)
  const cel = (id, coluna) => $(`tr[data-conta="${id}"] td[data-coluna="${coluna}"]`)
  const txt = (el) => (el?.textContent ?? '').replace(/\s+/g, ' ').trim()
  const clicar = async (el) => { assert.ok(el, 'o botão existe'); el.click(); await assentar() }
  const enviar = async () => { $('[data-janela="pago"] form').dispatchEvent(new dom.window.Event('submit', { bubbles: true, cancelable: true })); await assentar() }
  const pagos = () => banco.chamadas.filter((c) => c[1].endsWith('/pago'))
  return { banco, $, ids, cel, txt, clicar, enviar, pagos, fim: () => app.unmount() }
}

;(async () => {
  {
    const t = await tela()
    const { banco, $, ids, cel, txt, clicar, enviar, pagos } = t
    // Abre em Em aberto, com as contagens.
    assert.deepEqual(ids(), ['r1', 'b1', 's1'])
    assert.equal(txt($('[data-estado]')), 'Em aberto3 Pagas1 Todas'.replace(/ /g, '').replace('Em', 'Em '), 'as três opções')
    assert.equal($('[data-estado-opcao="abertas"]').getAttribute('aria-pressed'), 'true')
    // O PIX e o motivo na linha.
    assert.equal(txt(cel('r1', 'pagamento')), 'PIXcliente@exemplo.com')
    assert.equal(txt(cel('b1', 'pagamento')), 'TransferênciaBanco X · Ag. 0001 · Conta 12345-6')
    assert.equal(txt(cel('s1', 'pagamento')), '—')
    assert.equal(txt(cel('r1', 'observacao')), 'Reembolso Manutenção · pedido 261024E8WWBNPKcliente devolveu o frete combinado por mensagem')
    // No celular, o mesmo, no cartão.
    assert.match(txt($('[data-cartao="r1"]')), /PIX \/ conta: ?PIX cliente@exemplo\.com.*devolveu o frete/)
    assert.ok($('[data-cartao="r1"] [data-acao="pago"]'))

    // Copiar: a chave inteira, sem abrir a edição.
    const copiados = []
    Object.defineProperty(dom.window.navigator, 'clipboard', { value: { writeText: async (v) => { copiados.push(v) } }, configurable: true })
    const copiar = cel('r1', 'pagamento').querySelector('[data-copiar]')
    assert.equal(copiar.title, 'Copiar a chave PIX')
    await clicar(copiar)
    assert.deepEqual(copiados, ['cliente@exemplo.com'])
    assert.equal(copiar.title, 'Copiado')
    assert.equal($('[data-janela]'), null, 'copiar não abre janela')
    // Sem a permissão do navegador: copia pela seleção; se nem assim, diz.
    Object.defineProperty(dom.window.navigator, 'clipboard', { value: { writeText: async () => { throw new Error('negado') } }, configurable: true })
    document.execCommand = () => false
    await clicar(copiar)
    assert.match(copiar.title, /^Não deu para copiar/)
    document.execCommand = () => true
    await clicar(copiar)
    assert.equal(copiar.title, 'Copiado')

    // A janela do Pago: para quem, quanto, o PIX, o motivo e o dia de hoje.
    await clicar(cel('r1', 'pago').querySelector('[data-acao="pago"]'))
    assert.equal($('[data-janela="conta"]'), null, 'o botão não abre a edição')
    const j = $('[data-janela="pago"]')
    assert.match(txt(j), /^Marcar como paga/)
    assert.equal(txt(j.querySelector('[data-dado="agente"]')), 'Cliente Exemplo')
    assert.equal(txt(j.querySelector('[data-dado="valor"]')), 'R$ 91,20')
    assert.equal(txt(j.querySelector('[data-dado="pagamento"]')), 'cliente@exemplo.com')
    assert.equal(txt(j.querySelector('[data-dado="motivo"]')), 'cliente devolveu o frete combinado por mensagem')
    const dia = j.querySelector('[data-campo="pago_em"]')
    assert.match(dia.value, /^\d{4}-\d\d-\d\d$/)
    assert.equal(dia.max, dia.value, 'nunca depois de hoje')
    if (HOJE) assert.equal(dia.value, HOJE)
    // Cancelar não grava nada.
    await clicar([...j.querySelectorAll('button')].find((b) => txt(b) === 'Cancelar'))
    assert.equal($('[data-janela="pago"]'), null)
    assert.equal(pagos().length, 0)

    // Dois cliques: uma baixa só.
    await clicar(cel('r1', 'pago').querySelector('[data-acao="pago"]'))
    const d2 = $('[data-campo="pago_em"]')
    d2.value = '2026-12-10'
    d2.dispatchEvent(new dom.window.Event('input'))
    let soltar
    banco.segurar = new Promise((r) => { soltar = r })
    await enviar()
    assert.equal($('[data-acao="confirmar-pago"]').disabled, true)
    await enviar()
    await clicar($('[data-janela="pago"] button[title="Fechar"]'))
    assert.ok($('[data-janela="pago"]'), 'gravando, a janela não fecha')
    soltar(); banco.segurar = null
    await assentar()
    assert.deepEqual(pagos(), [['POST', '/api/financeiro/contas/pagar/r1/pago', { pago_em: '2026-12-10', visto: { valor: '91.20', agente_id: 'r1', pagamento: PIX } }]], 'vai o dia e o que a janela mostrava')
    assert.equal($('[data-janela="pago"]'), null)
    assert.deepEqual(ids(), ['b1', 's1'], 'sai de Em aberto')
    assert.match(txt($('[data-feito]')), /^Cliente Exemplo · R\$ 91,20: paga em 10\/12\/2026\./)
    assert.match(txt($('[data-estado]')), /Em aberto2Pagas2/)

    // Em Pagas: a data, e o clique na linha abre o Pago (nunca a edição), com o Desfazer.
    await clicar($('[data-estado-opcao="pagas"]'))
    assert.deepEqual(ids().sort(), ['p1', 'r1'])
    assert.equal(txt(cel('r1', 'pago')), '10/12/2026')
    assert.equal(cel('p1', 'pago').querySelector('span').title, 'Baixa de Harry Teste')
    assert.equal(txt(cel('p1', 'pagamento')), 'PIX (CPF)529.982.247-25')
    await clicar($('tr[data-conta="p1"]'))
    assert.equal($('[data-janela="conta"]'), null, 'a paga não abre a edição')
    assert.match(txt($('[data-janela="pago"]')), /^Conta paga.*Paga em ?01\/12\/2026 · Harry Teste.*Desfazer o Pago/)
    assert.equal($('[data-campo="pago_em"]'), null)
    await clicar($('[data-acao="desfazer-pago"]').closest('form') && [...$('[data-janela="pago"]').querySelectorAll('button')].find((b) => txt(b) === 'Fechar'))
    // O Desfazer do aviso.
    await clicar($('[data-acao="desfazer-aviso"]'))
    assert.deepEqual(pagos().at(-1), ['DELETE', '/api/financeiro/contas/pagar/r1/pago'])
    assert.match(txt($('[data-feito]')), /voltou para Em aberto/)
    assert.deepEqual(ids(), ['p1'])
    // Todas: tudo junto; e a aberta segue abrindo a edição.
    await clicar($('[data-estado-opcao="todas"]'))
    assert.equal(ids().length, 4)
    await clicar($('tr[data-conta="b1"]'))
    assert.ok($('[data-janela="conta"]'))
    assert.equal($('[data-janela="pago"]'), null)
    t.fim()
  }
  {
    // Outra pessoa pagou antes: o aviso, e a janela mostra a baixa que está lá, sem o Desfazer (o mesmo clique no
    // mesmo lugar apagaria a baixa certa).
    const t = await tela()
    const { banco, $, cel, txt, clicar, enviar, pagos } = t
    await clicar(cel('b1', 'pago').querySelector('[data-acao="pago"]'))
    Object.assign(banco.contas.find((c) => c.id === 'b1'), { pago_em: '2026-12-14', pago_por: 'Harry Teste' })
    await enviar()
    assert.match(txt($('[data-janela="pago"] [data-erro-pago]')), /já foi paga em 14\/12\/2026 por Harry Teste\. Não pague de novo/)
    assert.match(txt($('[data-janela="pago"]')), /Conta paga.*14\/12\/2026 · Harry Teste/)
    const so = () => [...$('[data-janela="pago"]').querySelectorAll('button:not([data-copiar])')].map((b) => txt(b) || b.title)
    assert.deepEqual(so(), ['Fechar', 'Fechar'], 'só o X e o Fechar')
    await enviar()
    assert.deepEqual(pagos().map((c) => c[0]), ['POST'], 'mandar de novo não desfaz')
    assert.equal(banco.contas.find((c) => c.id === 'b1').pago_em, '2026-12-14')
    // Aberta de propósito depois, aí sim tem o Desfazer.
    await clicar([...$('[data-janela="pago"]').querySelectorAll('button')].find((b) => txt(b) === 'Fechar'))
    await clicar($('[data-estado-opcao="pagas"]'))
    await clicar($('tr[data-conta="b1"]'))
    assert.ok($('[data-acao="desfazer-pago"]'))
    // E o contrário: outra pessoa já desfez; o botão não vira "Marcar como paga".
    Object.assign(banco.contas.find((c) => c.id === 'b1'), { pago_em: null, pago_por: null })
    await enviar()
    assert.match(txt($('[data-janela="pago"] [data-erro-pago]')), /já está em aberto/)
    assert.deepEqual(so(), ['Fechar', 'Fechar'])
    await enviar()
    assert.deepEqual(pagos().map((c) => c[0]), ['POST', 'DELETE'])
    t.fim()
  }
  {
    // O valor ou o PIX mudou com a tela aberta: não dá baixa; a janela passa a mostrar o de agora.
    const t = await tela()
    const { banco, $, cel, txt, clicar, enviar } = t
    await clicar(cel('r1', 'pago').querySelector('[data-acao="pago"]'))
    Object.assign(banco.contas.find((c) => c.id === 'r1'), { valor: '191.20', pagamento: { ...PIX, chave_pix: 'nova@exemplo.com' } })
    await enviar()
    const j = $('[data-janela="pago"]')
    assert.match(txt(j.querySelector('[data-erro-pago]')), /mudou enquanto a janela estava aberta/)
    assert.equal(txt(j.querySelector('[data-dado="valor"]')), 'R$ 191,20')
    assert.equal(txt(j.querySelector('[data-dado="pagamento"]')), 'nova@exemplo.com')
    assert.equal(banco.contas.find((c) => c.id === 'r1').pago_em, null)
    // Conferido, entra.
    await enviar()
    assert.equal($('[data-janela="pago"]'), null)
    assert.ok(banco.contas.find((c) => c.id === 'r1').pago_em)
    t.fim()
  }
  {
    // O teclado: o foco vai para a janela, o Tab gira nela, o Esc fecha e o foco volta ao botão.
    const t = await tela()
    const { $, cel, clicar } = t
    const botao = cel('r1', 'pago').querySelector('[data-acao="pago"]')
    botao.focus()
    await clicar(botao)
    const caixa = $('[data-janela="pago"] form')
    assert.equal(document.activeElement, caixa)
    const tecla = (el, key, mais = {}) => { const e = new dom.window.KeyboardEvent('keydown', { key, bubbles: true, cancelable: true, ...mais }); el.dispatchEvent(e); return e }
    tecla(caixa, 'Tab', { shiftKey: true })
    assert.equal(document.activeElement.dataset.acao, 'confirmar-pago', 'para trás: o último')
    tecla(document.activeElement, 'Tab')
    assert.equal(document.activeElement.title, 'Fechar', 'para a frente: volta ao primeiro')
    assert.equal(tecla(document.activeElement, 'Tab').defaultPrevented, false, 'no meio, o Tab de sempre')
    tecla(caixa, 'Escape')
    await assentar()
    assert.equal($('[data-janela="pago"]'), null)
    assert.equal(document.activeElement, botao)
    t.fim()
  }
  {
    // O aviso de erro sai pelo X e pelo Atualizar.
    const t = await tela()
    const { banco, $, cel, clicar, enviar } = t
    for (const tirar of ['[data-erro-pago] button', '[data-acao="atualizar"]']) {
      await clicar(cel('b1', 'pago').querySelector('[data-acao="pago"]'))
      await enviar()
      Object.assign(banco.contas.find((c) => c.id === 'b1'), { pago_em: null, pago_por: null })
      await clicar($('[data-acao="desfazer-aviso"]'))
      assert.ok($('[data-erro-pago]'), 'já estava em aberto')
      await clicar($(tirar))
      assert.equal($('[data-erro-pago]'), null, tirar)
    }
    t.fim()
  }
  {
    // O filtro feito em Em aberto vale em Pagas: um Fornecedor só com conta paga também tem a caixa dele.
    const t = await tela()
    const nomes = lib.opcoesDaColuna(CONTAS(), 'agente').map((o) => o.valor)
    assert.equal(nomes.length, 4, 'as caixas de todas as contas')
    // M-1120: as caixas percorrem as chaves do filtro (as colunas e a Categoria), sempre de todas as contas.
    assert.match(ler('components/ContasTabela.vue'), /opcoesDaColuna\(contas\.value, chave\)/)
    t.fim()
  }
  {
    // A baixa entrou e a resposta se perdeu: relê e mostra paga (ninguém clica de novo achando que não foi).
    const t = await tela()
    const { banco, $, ids, cel, txt, clicar, enviar, pagos } = t
    await clicar(cel('b1', 'pago').querySelector('[data-acao="pago"]'))
    banco.gravaEFalha = true
    await enviar()
    assert.match(txt($('[data-janela="pago"]')), /^Conta paga/)
    assert.deepEqual(ids(), ['r1', 's1'])
    assert.equal(pagos().length, 1)
    t.fim()
  }
  {
    // A conta foi excluída por outra pessoa: a janela fecha e o erro fica na tela.
    const t = await tela()
    const { banco, $, ids, cel, txt, clicar, enviar } = t
    await clicar(cel('b1', 'pago').querySelector('[data-acao="pago"]'))
    banco.contas = banco.contas.filter((c) => c.id !== 'b1')
    await enviar()
    assert.equal($('[data-janela="pago"]'), null)
    assert.match(txt($('[data-erro-pago]')), /Conta não encontrada/)
    assert.deepEqual(ids(), ['r1', 's1'])
    t.fim()
  }
  {
    // Uma leitura que já estava a caminho não traz a conta de volta para Em aberto.
    const t = await tela()
    const { banco, $, ids, cel, clicar, enviar } = t
    let soltar
    banco.leituraPresa = new Promise((r) => { soltar = r })
    await clicar($('[data-acao="atualizar"]'))
    await clicar(cel('r1', 'pago').querySelector('[data-acao="pago"]'))
    await enviar()
    soltar()
    await assentar()
    assert.deepEqual(ids(), ['b1', 's1'])
    t.fim()
  }
  {
    // Tudo pago: diz que não há conta em aberto. Sem nada: "Nenhuma conta."
    const t = await tela({ contas: [CONTAS()[3]] })
    assert.equal(t.txt(t.$('[data-vazio]')), 'Nenhuma conta em aberto.')
    t.fim()
    const v = await tela({ contas: [] })
    assert.equal(v.txt(v.$('[data-vazio]')), 'Nenhuma conta.')
    v.fim()
  }
  {
    // Sem dados de pagamento: a janela leva ao cadastro. Sem a caixinha Editar da Pagar: o botão apagado.
    const t = await tela()
    await t.clicar(t.cel('s1', 'pago').querySelector('[data-acao="pago"]'))
    assert.equal(t.$('[data-janela="pago"] [data-dado="pagamento"] a').getAttribute('href'), '/cadastros/financeiro-parceiro')
    t.fim()
    const n = await tela({ admin: false })
    const b = n.cel('r1', 'pago').querySelector('[data-acao="pago"]')
    assert.equal(b.disabled, true)
    b.disabled = false
    await n.clicar(b)
    assert.equal(n.$('[data-janela="pago"]'), null)
    n.fim()
    // M-974: quem não é administrador e tem Editar na Pagar dá o Pago (a mesma janela e a mesma rota).
    const g = await tela({ admin: false, permissoes: { financeiro_pagar: { view: true, edit: true } } })
    const bg = g.cel('r1', 'pago').querySelector('[data-acao="pago"]')
    assert.equal(bg.disabled, false)
    await g.clicar(bg)
    assert.ok(g.$('[data-janela="pago"]'), 'a janela do Pago abre')
    g.fim()
    // Sem dados de pagamento, para quem não é administrador: o cadastro em texto, sem o link (só admin).
    const g2 = await tela({ admin: false, permissoes: { financeiro_pagar: { view: true, edit: true } } })
    await g2.clicar(g2.cel('s1', 'pago').querySelector('[data-acao="pago"]'))
    const dado = g2.$('[data-janela="pago"] [data-dado="pagamento"]')
    assert.equal(dado.querySelector('a'), null, 'sem o link do cadastro')
    assert.match(g2.txt(dado), /Cadastros › Financeiro › Parceiro \(só o administrador\)\./)
    g2.fim()
  }
  {
    // A Receber: sem PIX e sem Pago; M-1102 (4): Em aberto | Recebidas | Todas, abre em Em aberto.
    const t = await tela({ tipo: 'receber', contas: [conta('c1', { tipo: 'receber', agente: 'Loja' })] })
    assert.equal(t.txt(t.$('[data-estado]')), 'Em aberto1Recebidas0Todas')
    assert.equal(t.$('[data-estado-opcao="abertas"]').getAttribute('aria-pressed'), 'true')
    assert.equal(t.$('[data-acao="pago"]'), null)
    assert.equal(t.$('td[data-coluna="pagamento"]'), null)
    assert.deepEqual(t.ids(), ['c1'])
    t.fim()
    // A conta a receber que veio de reembolso: excluir não manda clicar num Pago que não existe ali.
    const r = await tela({ tipo: 'receber', contas: [conta('c2', { tipo: 'receber', agente: 'Loja', origem: 'reembolso' })] })
    await r.clicar(r.$('tr[data-conta="c2"] input'))
    await r.clicar(r.$('[data-acao="excluir-selecionados"]'))
    assert.ok(document.querySelector('[data-contas-janela]'), 'a janela abriu')
    assert.equal(document.querySelector('[data-aviso="libera"]'), null)
    r.fim()
  }
  console.log('conta-paga-1512: ok')
})().catch((e) => { console.error(e); process.exit(1) })
