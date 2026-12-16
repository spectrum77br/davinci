// Run from apps/web: node tests/cadastro-centro-custo-sfc.cjs
// Cadastros › Centro de custo (M-76, Harry 25/11/2026): aba nova logo depois de Produtos, com a
// tela de Cadastros › Produtos sem a coluna Tipo e sem "Novo tipo". Trava:
//  - a aba (lib/navGroups) logo depois de Produtos, com a permissão de Produtos
//    (`cadastro_produtos`): quem vê Produtos vê o Centro de custo;
//  - o desenho: título "Centro de custo" sem descrição; recarregar e + Novo cadastro (azul) à
//    direita, sem + Novo tipo; colunas Nome | Ações (lápis e lixeira); as letras de
//    Cadastros › Produtos (cabeçalho 11px semibold, células text-xs, bordas, mesma altura);
//  - botões de mexer só para administrador;
//  - os pedidos ao servidor: criar e renomear (só o nome); o lápis de Celular/Eletro/Mala avisa
//    que não mudam de nome e não tem Salvar; a lixeira sempre pergunta antes (GET /uso) e, em
//    uso, mostra quantos usam e não tem Excluir.
// M-153 (Harry 28/11/2026): coluna "Tabela de Preços" (caixinha) entre Nome e Tabela de contas;
// Celular, Eletro e Mala marcados e travados; só admin marca/desmarca (grava na hora; recusado, a
// caixinha volta); linhas em A–Z; barra Atualizar | + Novo cadastro no tamanho de Cadastros › Produtos.
// M-413 (03/12/2026): o topo é o CadastrosTopo (título "Cadastros", as duas fileiras e a barra
// Atualizar | + Novo cadastro, os dois cheios na cor do tema); saiu o título "Centro de custo"; a
// moldura rola por dentro só a partir de 1024px.
// M-552 (06/12/2026): sem a coluna Ações; a caixinha de seleção da peça da M-550 na 1ª coluna; na
// barra Atualizar | + Incluir (branco, a janela do Novo cadastro) e a barra da peça à direita;
// clicar na linha (Nome, Tabela de contas) abre o lápis; a lixeira dos marcados exclui pela rota de
// lote (POST /api/centros-custo/excluir-varios). A tela montada de verdade, com os testes (a)…(j)
// do pedido: tests/cadastro-centro-custo-lote-m552.cjs. Aqui, o que já era conferido, no desenho
// novo.
// Só dados FALSOS; nenhuma rede.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileTemplate } = require('vue/compiler-sfc')

const transpile = (source, module = ts.ModuleKind.CommonJS) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module },
}).outputText

// ---------------------------------------------------------------- aba
{
  const exp = {}
  new Function('exports', 'require', transpile(fs.readFileSync(path.join(__dirname, '../lib/navGroups.ts'), 'utf8')))(exp, require)
  // M-148: Centro de custo saiu da primeira fileira e virou sub-aba do grupo Cadastros
  // (TABS_CADASTROS_GRUPO, em A–Z: logo depois de Categoria de venda), em /cadastros/centro-custo.
  assert.ok(!exp.TABS_CADASTROS.some((t) => t.label === 'Centro de custo'), 'fora da primeira fileira')
  // M-692 (10/12/2026): as sub-abas viraram grupos; Centro de custo é a única aba do grupo
  // Conciliação, o primeiro em A–Z (antes de Contas), e continua a aba de entrada.
  const labels = exp.TABS_CADASTROS_GRUPO.map((t) => t.label)
  const i = labels.indexOf('Conciliação')
  assert.equal(i, 0, 'Conciliação é o primeiro grupo em A–Z')
  // M-755 (11/12/2026): o grupo Contas saiu daqui (subiu para a aba Contas da primeira fileira).
  assert.deepEqual(labels.slice(i, i + 2), ['Conciliação', 'Estoque'], 'Conciliação no lugar da ordem alfabética')
  const grupo = exp.TABS_CADASTROS_GRUPO[i]
  assert.deepEqual(grupo.abas.map((t) => t.label), ['Centro de custo'], 'Conciliação: só Centro de custo')
  const aba = grupo.abas[0]
  assert.equal(aba.entrada, true, 'a aba de entrada de Cadastros (M-654)')
  assert.equal(aba.to, '/cadastros/centro-custo')
  assert.equal(aba.resource, 'cadastro_produtos', 'mesma permissão de Cadastros › Produtos')
  const ver = { role: 'user', permissions: { cadastro_produtos: { view: true } } }
  const nao = { role: 'user', permissions: { segmentos: { view: true } } }
  const ve = (u) => exp.allowedTabs(exp.TABS_CADASTROS_GRUPO, u).some((g) => g.label === 'Conciliação' && g.to === '/cadastros/centro-custo')
  assert.ok(ve(ver))
  assert.ok(!ve(nao))
  assert.ok(ve({ role: 'admin' }))
  assert.equal(exp.destinoDoGrupo(exp.TABS_CADASTROS_GRUPO, { role: 'admin' }), '/cadastros/centro-custo', 'o /cadastros abre aqui')
  const nomes = fs.readFileSync(path.join(__dirname, '../../api/app/historico/nomes.py'), 'utf8')
  assert.ok(nomes.includes('    "/cadastro-centro-custo": "Cadastros › Conciliação › Centro de custo",'), 'Histórico: nome da tela (registros antigos)')
  assert.ok(nomes.includes('    "/cadastros/centro-custo": "Cadastros › Conciliação › Centro de custo",'), 'Histórico: nome da sub-aba')
  // O endereço antigo leva à sub-aba.
  const cfg = fs.readFileSync(path.join(__dirname, '../nuxt.config.ts'), 'utf8')
  assert.ok(cfg.includes("'/cadastro-centro-custo': { redirect: '/cadastros/centro-custo' },"))
  assert.ok(nomes.includes('    "/api/centros-custo": "Cadastros › Conciliação › Centro de custo",'), 'Histórico: nome da API')
}

// ---------------------------------------------------------------- SFC
const filename = path.join(__dirname, '../pages/cadastro-centro-custo.vue')
const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
assert.deepEqual(errors, [])
const compiled = compileTemplate({ source: descriptor.template.content, filename, id: 'cad-cc' })
assert.deepEqual(compiled.errors, [])
new Function('exports', 'require', transpile(compiled.code))({}, require)
const tpl = descriptor.template.content
const script = descriptor.scriptSetup.content
{
  assert.match(script, /permission: \{ resource: 'cadastro_produtos', action: 'view' \}/)
  // M-148: a página mora em /cadastros/centro-custo, com a segunda fileira (grupo Cadastros) embaixo da primeira.
  assert.match(script, /path: '\/cadastros\/centro-custo',/)
  // M-413: o topo de Cadastros (título "Cadastros" + 1ª fileira) com a 2ª fileira e a barra; sem
  // RouteTabs nem PageHeader na página (saiu o título "Centro de custo").
  assert.match(tpl, /^\s*<div class="space-y-4 lg:-mb-\[3px\]">\s*(<!--[\s\S]*?-->\s*)?<CadastrosTopo>\s*<CadastrosSubAbas \/>/)
  assert.doesNotMatch(tpl, /<RouteTabs\b|<PageHeader\b/)
  assert.doesNotMatch(script, /TABS_CADASTROS/)
  const acoes = tpl.slice(tpl.indexOf('<template #barra>'), tpl.indexOf('</template>', tpl.indexOf('<template #barra>')))
  assert.ok(acoes.length > 0, 'a barra no slot do topo')
  // M-153: "recarregar" virou "Atualizar" (mesmo efeito); botões btn-sm de 28px (12px/500, raio 8px).
  assert.doesNotMatch(tpl, /recarregar/)
  // M-552: + Incluir no lugar do + Novo cadastro.
  assert.ok(acoes.indexOf('Atualizar') > 0 && acoes.indexOf('Atualizar') < acoes.indexOf('Incluir'), 'Atualizar, + Incluir')
  // M-413: só os dois botões, Atualizar cheio na cor do tema. M-552: o Atualizar também limpa a
  // seleção (`atualizar`, que relê com o `load` de antes).
  assert.equal((acoes.match(/<button\b/g) || []).length, 2)
  assert.match(acoes, /<button class="btn btn-sm btn-primary h-7 py-0" :disabled="loading" data-acao="atualizar" @click="atualizar">\s*<RefreshCw/)
  assert.match(script, /async function atualizar\(\) \{\s*selecao\.limpar\(\)\s*await load\(\)\s*\}/)
  assert.doesNotMatch(acoes, /btn-ghost/)
  assert.doesNotMatch(tpl, /Novo tipo/, 'sem + Novo tipo')
  assert.doesNotMatch(tpl.replace(/<!--[\s\S]*?-->/g, ''), /novo-cadastro|Novo cadastro/, 'M-552: saiu o + Novo cadastro')
  // M-552: + Incluir branco (sem btn-primary), para todos; desligado com a dica para quem não é admin.
  assert.match(acoes, /<button\s+type="button"\s+class="btn btn-sm h-7 py-0"\s+:disabled="!isAdmin"\s+:title="isAdmin \? undefined : 'Só administrador'"\s+data-acao="incluir"\s+@click="abrirCadastro\(\)"/, '+ Incluir branco')
  assert.match(acoes, /<SelecaoLoteBarra :selecao="selecao"/, 'a barra da peça à direita')
  const ths = [...tpl.matchAll(/<th\b[^>]*>([^<]*)<\/th>/g)]
  // M-136: "Tabela de contas" antes de Ações, sem a coluna Tipo. M-153: "Tabela de Preços" entre Nome e ela; M-527 (06/12/2026): o nome virou "Vendas" (a chave tabela_precos fica).
  // M-552: sem Ações; a caixinha de seleção na frente (cabeçalho vazio, com o nome para o leitor de tela).
  assert.deepEqual(ths.map((m) => m[1]), ['', 'Nome', 'Vendas', 'Compras', 'Tabela de contas'], 'sem a coluna Tipo nem Ações (M-674: + Compras)')
  // M-241 (02/12/2026): cabeçalho da .tabela-padrao (11px/700 na cor do tema, no centro e o Nome à
  // esquerda): no <th> só o recuo. M-552: a 1ª coluna (que a .tabela-padrao põe à esquerda) é a da
  // caixinha; o Nome segue à esquerda com text-left.
  assert.equal(ths[0][0], '<th class="px-2 py-2" aria-label="Seleção"></th>')
  assert.equal(ths[1][0], '<th class="px-2 py-2 text-left">Nome</th>')
  for (const m of ths.slice(2)) assert.match(m[0], /<th class="px-2 py-2">/, 'cabeçalho só com o recuo')
  // Larguras: table-fixed; a caixinha com 32px; Tabela de Preços com 144px; Nome e Tabela de contas
  // sem largura (dividem o resto em partes iguais). M-552: saiu a de Ações (80px).
  assert.match(tpl, /<table class="tabela-padrao w-full table-fixed text-sm border-collapse">/)
  const cols = [...tpl.matchAll(/<col\b([^>]*)\/>/g)].map((m) => m[1].trim())
  assert.deepEqual(cols, ['class="w-8" data-coluna="selecao"', '', 'class="w-[144px]" data-coluna="tabela-precos"', 'class="w-[144px]" data-coluna="compras"', ''])
  const thClasse = (i) => ths[i][0].match(/class="([^"]*)"/)[1]
  assert.equal(thClasse(3), thClasse(2), 'cabeçalho Tabela de contas igual ao de Vendas')
  for (const m of ths) assert.doesNotMatch(m[0], /\bw-/, 'as larguras ficam no colgroup')
  const iLinha = tpl.search(/<tr\s+v-for="c in centrosAZ"/)
  assert.ok(iLinha > 0, 'as linhas em A–Z (centrosAZ)')
  const linha = tpl.slice(iLinha, tpl.indexOf('</tr>', iLinha))
  assert.match(linha, /class="h-8"\s/, 'linhas da mesma altura, sem hover próprio')
  // M-241: sem borda, letra, negrito nem alinhamento próprios nas células (os da .tabela-padrao).
  // M-552: só a caixinha no meio (text-center) e o Nome à esquerda (text-left), porque a 1ª coluna
  // agora é a da caixinha.
  const alinhamento = { selecao: 'text-center', nome: 'text-left' }
  for (const td of linha.match(/<td\b[^>]*>/g)) {
    assert.doesNotMatch(td, /border|text-xs|font-medium/, td)
    const col = /data-coluna="([^"]+)"/.exec(td)?.[1]
    for (const lado of ['text-left', 'text-center']) {
      if (alinhamento[col] === lado) assert.ok(td.includes(lado), td)
      else assert.ok(!td.includes(lado), td)
    }
  }
  // M-552: a caixinha de seleção da peça na 1ª célula; ela e a Vendas não deixam o clique chegar à
  // linha (a linha abre a janela do lápis, só para o administrador; Enter também).
  assert.match(linha, /<td class="px-2 py-1 text-center" data-coluna="selecao" @click\.stop>\s*<SelecaoLoteCaixa :selecao="selecao" :item="c" \/>/)
  assert.match(linha, /<td class="px-2 py-1" data-coluna="tabela-precos" :title="tabelaTitulo\(c\)" @click\.stop>/)
  assert.match(linha, /@click="abrirLinha\(c\)"/)
  assert.match(linha, /@keydown\.enter\.self="abrirLinha\(c\)"/)
  assert.match(linha, /:tabindex="isAdmin \? 0 : undefined"/)
  // M-153: a caixinha de 16px no meio da célula; travada nos fixos, para quem não é admin e enquanto grava.
  const caixa = linha.match(/<td [^>]*data-coluna="tabela-precos"[^>]*>([\s\S]*?)<\/td>/)
  assert.ok(caixa, 'célula da Tabela de Preços')
  assert.match(caixa[0], /class="px-2 py-1"/)
  assert.match(caixa[1], /type="checkbox"\s+class="size-4 align-middle accent-primary"/, 'caixinha na cor do tema')
  assert.match(caixa[1], /:checked="!!c\.tabela_precos"/)
  assert.match(caixa[1], /:disabled="tabelaTravada\(c\)"/)
  assert.match(caixa[1], /:aria-label="`Vendas: \$\{c\.nome\}`"/, 'M-527: a caixinha se chama Vendas')
  assert.match(caixa[1], /@change="alternarTabela\(c, \$event\)"/)
  // A célula da Tabela de contas: só o texto que veio do servidor, "—" quando vazio; sem campo,
  // menu, link nem clique.
  const celula = linha.match(/<td [^>]*data-coluna="tabela-contas"[^>]*>([\s\S]*?)<\/td>/)
  assert.ok(celula, 'célula da Tabela de contas')
  assert.equal(celula[1], "{{ c.tabela_contas || '—' }}")
  assert.match(celula[0], /class="px-2 py-1 truncate"/, 'a letra comum, no centro')
  assert.doesNotMatch(celula[0], /@click|<input|<select|<a |NuxtLink|v-model/)
  // + Novo cadastro e lápis continuam só com o nome.
  const janela = tpl.slice(tpl.indexOf('data-janela="cadastro"'))
  assert.equal((janela.match(/<input/g) || []).length, 1, 'só o campo Nome')
  assert.doesNotMatch(janela, /<select|tabela_contas|Tabela de contas|tabela_precos|Tabela de Preços|Vendas/, 'centro novo nasce desmarcado (marca-se depois)')
  // M-552: saíram o lápis e a lixeira de um por vez (a linha abre o lápis; a lixeira é a da barra).
  assert.doesNotMatch(tpl, /<Pencil|<Trash2|data-acao="editar"|data-acao="excluir"/, 'sem lápis nem lixeira na linha')
  assert.doesNotMatch(script, /Pencil|Trash2/)
  for (const m of tpl.matchAll(/colspan="(\d+)"/g)) assert.equal(m[1], '5')
  const produtos = fs.readFileSync(path.join(__dirname, '../pages/cadastro-produtos.vue'), 'utf8')
  // M-241 (02/12/2026): esta tabela e a de Cadastros › Produtos no mesmo padrão do tema: uma
  // moldura só, por fora (0,75px, raio 4px), e o thead sem fundo próprio (o cabeçalho vem da
  // .tabela-padrao). M-413: rola por dentro só a partir de 1024px (max(240px, 100vh − 290px); M-692:
  // três fileiras, 340px).
  for (const trecho of [
    '<div class="rounded border-[0.75px] overflow-x-auto lg:overflow-auto lg:max-h-[max(240px,calc(100vh-340px))] max-w-3xl">',
    '<thead class="sticky top-0 z-10">',
  ]) {
    assert.ok(tpl.includes(trecho), trecho)
    assert.ok(produtos.includes(trecho), `Cadastros › Produtos: ${trecho}`)
  }
  // Lápis de um fixo: o aviso e o campo travado, sem Salvar.
  assert.match(tpl, /v-if="cadEditando\?\.fixo"[\s\S]{0,300}data-aviso="fixo"[\s\S]{0,40}\{\{ MSG_FIXO \}\}/)
  assert.match(tpl, /:disabled="cadEditando\?\.fixo"/)
  assert.match(tpl, /<Button v-if="!cadEditando\?\.fixo"[^>]*data-acao="salvar-cadastro"/)
  assert.match(tpl, /maxlength="60"/)
  // M-552: a janela de exclusão de um por vez saiu (a da peça pergunta, com o detalhe do servidor);
  // a rota de lote no lugar do GET /uso + DELETE.
  assert.doesNotMatch(tpl, /data-janela="excluir"|confirmar-exclusao/)
  assert.doesNotMatch(script, /\/uso`|method: 'DELETE'/)
  assert.match(script, /rotaDeLote<Centro>\(\{ api, url: '\/api\/centros-custo\/excluir-varios', idDe: \(c\) => c\.id \}\)/)
  // O texto da janela de antes, na janela da peça.
  assert.match(tpl, /<template #janela="\{ itens, detalhes \}">[\s\S]{0,200}data-aviso="livre">\{\{ ninguemUsa\(itens, detalhes\) \}\}<\/p>/)
}

// ---------------------------------------------------------------- script setup com api falso
const pageScript = script.replace(/^import[\s\S]*?from\s+'[^']+'\s*$/gm, '')
// M-552: a peça de seleção da M-550 (o import que sai acima), de verdade.
const lote = {}
new Function('exports', 'require', transpile(fs.readFileSync(path.join(__dirname, '../composables/useSelecaoLote.ts'), 'utf8')))(lote, require)
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor
const factory = new AsyncFunction(
  'ref', 'computed', 'definePageMeta', 'useApi', 'useAuthStore', 'TABS_CADASTROS',
  'detalheTextoLote', 'numeroLote', 'rotaDeLote', 'useSelecaoLote',
  transpile(pageScript, ts.ModuleKind.ESNext) + `\nreturn {
    centros, error, load, isAdmin, MSG_FIXO,
    centrosAZ, MSG_FIXO_TABELA, tabelaSalvando, tabelaTravada, tabelaTitulo, alternarTabela,
    cadAberto, cadEditando, cadNome, cadErro, abrirCadastro, salvarCadastro,
    selecao, atualizar, abrirLinha, fraseLote, ninguemUsa,
  }`,
)

const CENTROS = [
  { id: 'cc-cel', nome: 'Celular', fixo: true, segment_id: 'r-cel', tabela_contas: 'Contas Celular', tabela_precos: true },
  { id: 'cc-ele', nome: 'Eletro', fixo: true, segment_id: 'r-ele', tabela_contas: 'Contas Eletro', tabela_precos: true },
  { id: 'cc-mala', nome: 'Mala', fixo: true, segment_id: 'r-mala', tabela_contas: 'Contas Mala', tabela_precos: true },
  { id: 'cc-brinq', nome: 'Brinquedos', fixo: false, segment_id: null, tabela_contas: null, tabela_precos: false },
]
const erro = (status, detail) => Object.assign(new Error(String(status)), { data: { detail } })

async function pagina({ role = 'admin', respostas = {} } = {}) {
  const calls = []
  const api = (url, opts = {}) => {
    calls.push({ url, method: opts.method || 'GET', body: opts.body })
    const r = respostas[`${opts.method || 'GET'} ${url}`]
    if (typeof r === 'function') return r(opts)
    if (r instanceof Error) return Promise.reject(r)
    if (r !== undefined) return Promise.resolve(r)
    if (url === '/api/centros-custo') return Promise.resolve(CENTROS.map((c) => ({ ...c })))
    return Promise.resolve({})
  }
  const p = await factory(Vue.ref, Vue.computed, () => {}, () => ({ api }), () => ({ user: { role } }), [], lote.detalheTextoLote, lote.numeroLote, lote.rotaDeLote, lote.useSelecaoLote)
  return { p, calls }
}

;(async () => {
  // carrega a tabela; só admin mexe
  {
    const { p } = await pagina()
    assert.deepEqual(p.centros.value.map((c) => c.nome), ['Celular', 'Eletro', 'Mala', 'Brinquedos'])
    // M-136: a tela mostra a tabela de contas como veio (vazio vira "—" no template).
    assert.deepEqual(p.centros.value.map((c) => c.tabela_contas || '—'), ['Contas Celular', 'Contas Eletro', 'Contas Mala', '—'])
    assert.equal(p.isAdmin.value, true)
    const { p: q } = await pagina({ role: 'user' })
    assert.equal(q.isAdmin.value, false)
  }
  // + Novo cadastro: só o nome; repetido mostra a frase do servidor
  {
    const { p, calls } = await pagina({
      respostas: { 'POST /api/centros-custo': erro(409, { code: 'nome_repetido', mensagem: 'Já existe o centro de custo “Mala”.' }) },
    })
    p.abrirCadastro()
    await p.salvarCadastro()
    assert.equal(p.cadErro.value, 'Digite o nome.')
    assert.ok(!calls.some((c) => c.method === 'POST'))
    p.cadNome.value = 'mala'
    await p.salvarCadastro()
    assert.deepEqual(calls.at(-1), { url: '/api/centros-custo', method: 'POST', body: { nome: 'mala' } })
    assert.equal(p.cadErro.value, 'Já existe o centro de custo “Mala”.')
    assert.equal(p.cadAberto.value, true, 'a janela fica aberta com o erro')
  }
  {
    const { p, calls } = await pagina()
    p.abrirCadastro()
    p.cadNome.value = 'Brinquedos 2'
    await p.salvarCadastro()
    assert.deepEqual(calls.filter((c) => c.method === 'POST'), [{ url: '/api/centros-custo', method: 'POST', body: { nome: 'Brinquedos 2' } }])
    assert.equal(p.cadAberto.value, false)
    assert.equal(calls.at(-1).url, '/api/centros-custo', 'recarrega a lista')
  }
  // lápis: renomeia um centro novo; o de um fixo mostra a frase (a mesma do servidor)
  {
    const { p, calls } = await pagina()
    p.abrirCadastro(CENTROS[3])
    assert.equal(p.cadNome.value, 'Brinquedos')
    p.cadNome.value = 'Jogos'
    await p.salvarCadastro()
    assert.deepEqual(calls.find((c) => c.method === 'PATCH'), { url: '/api/centros-custo/cc-brinq', method: 'PATCH', body: { nome: 'Jogos' } })
    p.abrirCadastro(CENTROS[2])
    assert.equal(p.cadEditando.value.fixo, true)
    assert.equal(p.MSG_FIXO, 'Celular, Eletro e Mala não mudam de nome: o sistema procura esses nomes em outras telas.')
    const api = fs.readFileSync(path.join(__dirname, '../../api/app/services/centros_custo.py'), 'utf8')
    assert.ok(api.replace(/"\s*\n\s*"/g, '').includes(p.MSG_FIXO), 'a mesma frase do servidor')
  }
  // M-552: a lixeira dos marcados (a peça) — pergunta antes, com o detalhe do servidor (o "só
  // conferir" da rota de lote); Mala (fixo) é recusada pelo servidor e nada sai.
  {
    const FIXO = 'fixo, não pode sair'
    const { p, calls } = await pagina({
      respostas: {
        'POST /api/centros-custo/excluir-varios': (opts) => Promise.resolve(
          opts.body.so_conferir
            ? { detalhes: { 'cc-mala': FIXO }, recusados: [] }
            : { excluidos: [], recusados: [{ id: 'cc-mala', nome: 'Mala', motivo: FIXO }], notas: [] },
        ),
      },
    })
    const mala = p.centros.value.find((c) => c.id === 'cc-mala')
    p.selecao.alternar(mala)
    await p.selecao.abrir(p.selecao.excluir)
    assert.deepEqual(calls.filter((c) => c.method === 'POST'), [{ url: '/api/centros-custo/excluir-varios', method: 'POST', body: { ids: ['cc-mala'], so_conferir: true } }])
    assert.equal(p.selecao.detalheTexto(mala), FIXO)
    assert.equal(p.selecao.frase, 'Excluir “Mala”?', 'a pergunta de antes')
    assert.equal(p.ninguemUsa([mala], p.selecao.detalhes), '', 'em uso/fixo: sem o "Ninguém usa"')
    assert.ok(!calls.some((c) => c.method === 'DELETE'), 'nada é excluído')
    await p.selecao.confirmar()
    assert.deepEqual(p.selecao.resultado.recusados, [{ id: 'cc-mala', nome: 'Mala', motivo: FIXO }])
    assert.equal(p.selecao.marcado(mala), true, 'a recusada segue marcada')
  }
  // a lixeira de um centro sem uso: confirma e exclui (só o Excluir manda a exclusão)
  {
    const { p, calls } = await pagina({
      respostas: {
        'POST /api/centros-custo/excluir-varios': (opts) => Promise.resolve(
          opts.body.so_conferir ? { detalhes: { 'cc-brinq': 'sem uso' }, recusados: [] } : { excluidos: ['cc-brinq'], recusados: [], notas: [] },
        ),
      },
    })
    const brinq = p.centros.value.find((c) => c.id === 'cc-brinq')
    p.selecao.alternar(brinq)
    await p.selecao.abrir(p.selecao.excluir)
    assert.equal(p.ninguemUsa([brinq], p.selecao.detalhes), 'Ninguém usa este centro de custo.')
    assert.equal(calls.filter((c) => c.method === 'POST' && !c.body.so_conferir).length, 0, 'nada é excluído antes da confirmação')
    await p.selecao.confirmar()
    assert.deepEqual(calls.filter((c) => c.method === 'POST' && !c.body.so_conferir).map((c) => c.body), [{ ids: ['cc-brinq'], confirmados: ['cc-brinq'], vistos: { 'cc-brinq': 'sem uso' } }])
    assert.equal(p.selecao.janelaAcao, null)
    assert.equal(p.selecao.textoResultado, '1 excluído.')
    assert.equal(calls.at(-1).url, '/api/centros-custo', 'relê a lista')
  }
  // a recusa do servidor na exclusão aparece como veio (e o item segue marcado)
  {
    const msg = 'em uso: passou a ser usado agora. Atualize e tente de novo.'
    const { p } = await pagina({
      respostas: {
        'POST /api/centros-custo/excluir-varios': (opts) => Promise.resolve(
          opts.body.so_conferir ? { detalhes: { 'cc-brinq': 'sem uso' }, recusados: [] } : { excluidos: [], recusados: [{ id: 'cc-brinq', nome: 'Brinquedos', motivo: msg }], notas: [] },
        ),
      },
    })
    const brinq = p.centros.value.find((c) => c.id === 'cc-brinq')
    p.selecao.alternar(brinq)
    await p.selecao.abrir(p.selecao.excluir)
    await p.selecao.confirmar()
    assert.equal(p.selecao.textoResultado, '0 excluídos; 1 recusado:')
    assert.deepEqual(p.selecao.resultado.recusados.map((r) => r.motivo), [msg])
    assert.equal(p.selecao.marcado(p.centros.value.find((c) => c.id === 'cc-brinq')), true)
  }
  // M-552: clicar na linha abre o lápis só para o administrador; o Atualizar limpa a seleção.
  {
    const { p, calls } = await pagina()
    p.abrirLinha(CENTROS[3])
    assert.equal(p.cadAberto.value, true)
    assert.equal(p.cadEditando.value.id, 'cc-brinq')
    p.selecao.alternar(p.centros.value[0])
    assert.equal(p.selecao.selecionados.length, 1)
    const n = calls.length
    await p.atualizar()
    assert.equal(calls.length, n + 1)
    assert.equal(p.selecao.selecionados.length, 0)
    const { p: q } = await pagina({ role: 'user' })
    q.abrirLinha(CENTROS[3])
    assert.equal(q.cadAberto.value, false, 'quem não é admin: a linha não abre')
    q.selecao.alternar(q.centros.value[0])
    assert.equal(q.selecao.selecionados.length, 0, 'nem marca')
  }
  // M-153: as linhas em A–Z (Brinquedos antes de Celular), só na tela.
  {
    const { p } = await pagina()
    assert.deepEqual(p.centrosAZ.value.map((c) => c.nome), ['Brinquedos', 'Celular', 'Eletro', 'Mala'])
    assert.deepEqual(p.centros.value.map((c) => c.nome), ['Celular', 'Eletro', 'Mala', 'Brinquedos'], 'a lista da API não é mexida')
  }
  // M-153: marcar grava na hora e a linha mostra "Contas Brinquedos"; os fixos ficam travados.
  {
    const marcado = { id: 'cc-brinq', nome: 'Brinquedos', fixo: false, segment_id: 'r-brinq', tabela_contas: 'Contas Brinquedos', tabela_precos: true }
    const { p, calls } = await pagina({ respostas: { 'PATCH /api/centros-custo/cc-brinq/tabela-precos': marcado } })
    const brinq = p.centros.value.find((c) => c.id === 'cc-brinq')
    const mala = p.centros.value.find((c) => c.id === 'cc-mala')
    assert.equal(p.tabelaTravada(mala), true, 'fixo travado')
    assert.equal(p.tabelaTitulo(mala), 'Celular, Eletro e Mala ficam sempre na tela Vendas.')
    assert.equal(p.tabelaTravada(brinq), false)
    const ev = { target: { checked: true } }
    await p.alternarTabela(brinq, ev)
    assert.deepEqual(calls.at(-1), { url: '/api/centros-custo/cc-brinq/tabela-precos', method: 'PATCH', body: { tabela_precos: true } })
    assert.equal(brinq.tabela_precos, true)
    assert.equal(brinq.tabela_contas, 'Contas Brinquedos')
    assert.equal(ev.target.checked, true)
    assert.equal(p.tabelaSalvando.value, null)
    // Clicar num fixo não chama o servidor e a caixinha volta marcada.
    const n = calls.length
    const ev2 = { target: { checked: false } }
    await p.alternarTabela(mala, ev2)
    assert.equal(calls.length, n)
    assert.equal(ev2.target.checked, true)
    // A frase dos fixos é a mesma do servidor.
    const api = fs.readFileSync(path.join(__dirname, '../../api/app/services/centros_custo.py'), 'utf8')
    assert.ok(api.includes(p.MSG_FIXO_TABELA))
  }
  // M-153: desmarcar recusado (categoria de venda, conta ou linha): a mensagem e a caixinha volta marcada.
  {
    const msg = '“Brinquedos” não pode sair da Tabela de Preços: tem 1 categoria de venda. Só sai sem categoria de venda (nem desativada), sem conta na aba Contas e sem linha na Tabela de Preços.'
    const { p } = await pagina({
      respostas: {
        '/api/centros-custo': undefined,
        'PATCH /api/centros-custo/cc-brinq/tabela-precos': erro(409, { code: 'centro_em_uso_na_tabela', mensagem: msg }),
      },
    })
    const brinq = p.centros.value.find((c) => c.id === 'cc-brinq')
    brinq.tabela_precos = true
    const ev = { target: { checked: false } }
    await p.alternarTabela(brinq, ev)
    assert.equal(p.error.value, msg)
    assert.equal(ev.target.checked, true, 'volta marcada')
    assert.equal(brinq.tabela_precos, true)
  }
  // M-153: quem não é admin vê travada e nada grava.
  {
    const { p, calls } = await pagina({ role: 'user' })
    const brinq = p.centros.value.find((c) => c.id === 'cc-brinq')
    assert.equal(p.tabelaTravada(brinq), true)
    assert.equal(p.tabelaTitulo(brinq), 'Só o administrador marca ou desmarca.')
    const ev = { target: { checked: true } }
    await p.alternarTabela(brinq, ev)
    assert.ok(!calls.some((c) => c.method === 'PATCH'))
    assert.equal(ev.target.checked, false)
  }
  console.log('cadastro-centro-custo-sfc: ok')
})().catch((e) => { console.error(e); process.exit(1) })
