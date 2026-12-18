// Run from apps/web: node tests/cadastro-produtos-sfc.cjs
// Cadastros › Produtos (M-29, Harry 24/11/2026): aba nova depois de Integrações com a
// tabela Tipo | Nome (categorias e tags de envio). Trava:
//  - a aba (lib/navGroups) depois de Integrações, com a permissão `cadastro_produtos`;
//  - o desenho: título "Produtos" sem descrição; recarregar, + Novo tipo e + Novo cadastro
//    (azul) à direita; colunas Tipo | Nome | Ações (lápis e lixeira); letras da aba Contas
//    da Tabela de Preços (cabeçalho 11px semibold, células text-xs, bordas, mesma altura);
//  - botões de mexer só para administrador;
//  - os pedidos ao servidor: criar/renomear tipo, criar/editar cadastro, a lixeira sempre
//    pergunta antes (GET /uso) e vai com confirmar=true; categoria em uso só avisa (sem
//    Excluir); tag em uso no lápis pede "Trocar mesmo assim?" e reenvia com confirmar.
//  - M-75: coluna "Centro de custo" (Tipo | Nome | Centro de custo | Ações, "—" nas linhas sem
//    centro); tipo "Categoria de venda" (os segmentos filhos) pede o centro de custo no Novo
//    cadastro e vai pelas rotas /categorias-venda (criar, renomear, uso, excluir sem confirmar);
//    a marca "inativa"; o tipo não troca com os outros no lápis.
//  - M-76: a aba "Centro de custo" vem logo depois de Produtos (tests/cadastro-centro-custo-sfc.cjs
//    trava a tela dela); o menu "Centro de custo" é a lista de Cadastros › Centro de custo e o
//    centro novo (aceita_categoria false) avisa e trava o Salvar.
//  - M-84: a coluna "Centro de custo" saiu da tabela (Tipo | Nome | Ações); o centro segue no
//    Novo cadastro e no lápis da Categoria de venda.
//  - M-89: coluna "Tabela" antes de Tipo (Tabela | Tipo | Nome | Ações); "Tipo de conta" (Lojas)
//    só para ver ("—" em Ações, fora dos menus, sem renomear); o Novo cadastro escolhe primeiro a
//    Tabela (Produtos 2 → Categoria/Tag de envio; Contas … → Categoria de venda, com o centro da
//    tabela; centro sem raiz fora do menu); no lápis a Tabela só aparece.
//  - M-90: lixeira da Categoria de venda em uso não bloqueia — quadro vermelho, "Transferir
//    para" (escolha única entre os destinos do servidor), textos da transferência, botão
//    "Transferir e excluir" apagado até escolher e DELETE com ?destino_id=; sem uso, os avisos
//    do servidor (nome reservado, produtos da tela Produtos sem segmento) e DELETE simples.
//  - M-105: barra Excel | Atualizar ("recarregar" mudou de nome) | + Novo tipo | + Novo cadastro,
//    todos btn btn-sm h-7 py-0 com a cor de antes; o Excel baixa todas as linhas (Tabela | Tipo |
//    Nome, sem Ações) num .csv como o da Tabela de Preços (cadastros-produtos-<dia>.csv).
//  - M-106: botão Layout ▾ no começo da barra (antes do Excel) (btn btn-sm h-7 py-0 + setinha, borda azul com
//    filtro ligado) com os filtros de linha Tabela | Tipo | Nome (caixinhas, Marcar todas ·
//    Limpar); começa tudo marcado; a linha aparece com os três marcados; sem linha, o texto
//    "Nenhum cadastro com esses filtros."; o Atualizar mantém o marcado; valor novo entra marcado.
//  - M-107: o tipo "Cor" (Tabela Produtos 2) vem do servidor como os outros — entra no menu Tipo
//    do Novo cadastro do Produtos 2 (não no das Contas) e vai pelo POST de sempre; cor em uso
//    (GET /uso bloqueia) só avisa, sem Excluir; renomear a cor vai pelo PATCH de sempre.
//  - M-122: o tipo "Condição" (Tabela Produtos 2) com Avulso, Novo e Salvado vem do servidor como
//    os outros — as linhas na ordem do servidor, no menu Tipo do Produtos 2, POST de sempre;
//    condição em uso (GET /uso bloqueia) só avisa, sem Excluir.
//  - M-148: Cadastros virou grupo e esta tela virou CINCO sub-abas dele (Produtos categoria,
//    Produtos condições, Produtos cor, Tag de envio e Categoria de venda), numa página só
//    (definePageMeta.path /cadastros/:aba(…)); cada sub-aba mostra só as linhas do tipo dela, em
//    A–Z (Categoria de venda: por centro e nome), "Nome | Ações" (Categoria de venda: "Centro de
//    custo | Nome | Ações", o centro pelo nome); título = nome da sub-aba; barra Layout | Excel |
//    Atualizar | + Novo cadastro (saiu o + Novo tipo); o Novo cadastro já no tipo da sub-aba (na
//    Categoria de venda, o menu Centro de custo); saíram a coluna Tabela (e o menu Tabela da
//    janela) e as linhas "Lojas | Tipo de conta"; o Layout filtra pelas colunas da sub-aba; o
//    Excel baixa as linhas da sub-aba. A lixeira e o lápis são os de antes.
//  - M-203: a Produtos categoria também tem "Centro de custo | Nome | Ações" (Layout e Excel
//    juntos), por centro e nome ("—" sem centro); o Novo cadastro do tipo Categoria pede o centro
//    entre Tipo e Nome (todos os centros, A–Z) e manda `centro_custo_id` no POST de sempre; no
//    lápis da Categoria, Tipo e centro travados e só o nome vai.
//  - M-208: sub-abas novas "Produtos composição" (tipo Composição) e "Produtos modelo" (tipo
//    Modelo) — "Centro de custo | Nome | Estrutura | Ações" e "Centro de custo | Nome | Ações"
//    (Layout e Excel com as mesmas colunas), por centro e nome em A–Z com o número na ordem (Kit 2
//    antes de Kit 10; M6 antes de ME1); a Estrutura em letra de máquina 12px ("—" vazia); o menu
//    Tipo em A–Z com os seis tipos; Composição e Modelo pedem o centro (todos, A–Z) como a
//    Categoria, com o exemplo do Nome de cada um e, na Composição, a Estrutura ("ex.: +a001"); o
//    POST de sempre com `centro_custo_id` (e `estrutura`); no lápis, Tipo e centro travados e o
//    PATCH de sempre com a `estrutura` (só na Composição); em uso, a lixeira só avisa.
//  - M-209: a tabela no visual da sub-aba Tabela de Preços (pages/pricing/[tab].vue) nas sete
//    sub-abas: sem linha vertical (nem no cabeçalho); cabeçalho branco, sem borda, 24px, 11px/600,
//    linha 14px, no centro; linhas de 34px só com o traço de cima; células 12px/400 no centro,
//    recuo 4px; a 1ª coluna que aparece (Centro de custo; sem ele, o Nome) à esquerda com recuo de
//    8px; moldura de 1px com raio de 4px; largura, lápis e lixeira como antes. Conferido também no
//    HTML de verdade (SSR) de Produtos modelo, Produtos composição e Produtos cor.
//  - M-323: na Categoria de venda, "Obedece a margem mínima" entre Nome e Ações (190px; caixinha
//    pelo valor, "—" sem ele; linha de aviso em 4 colunas); só o administrador altera; o clique manda
//    um PATCH só com a chave, trava a coluna enquanto grava, desfaz no erro (faixa vermelha); Novo
//    cadastro com a caixinha marcada e travada (POST igual); lápis manda só o que mudou; Excel com
//    Sim/Não/—; sem o campo em nenhuma linha, tudo como antes.
//  - M-361: na Tag de envio, "Cidade" entre Nome e Ações (no centro, "—" vazia; linha de aviso em 3
//    colunas); o campo "Cidade" embaixo do Nome (opcional, 60 letras); o POST só leva a cidade
//    preenchida (sem espaço nas pontas), o lápis só quando mudou (vazia = null); Excel com "Cidade"
//    depois do Nome; Layout sem filtro novo; outros cadastros iguais; sem `tag_com_cidade` na
//    resposta, tudo como antes.
//  - M-413: o topo é o CadastrosTopo (título "Cadastros", as duas fileiras e a barra); sem
//    RouteTabs nem PageHeader na página e sem o título com o nome da sub-aba; barra Layout | Excel |
//    Atualizar | + Novo cadastro com Atualizar e Novo cadastro cheios na cor do tema; o menu do
//    Layout abre alinhado à esquerda do botão (sem âncora); a moldura rola por dentro só a partir
//    de 1024px (max(240px, 100vh − 290px); 340px desde a M-692). No HTML de verdade (o CadastrosTopo de verdade
//    registrado), "Cadastros" uma vez e o + Novo cadastro só para o administrador.
//  - M-551: nas seis sub-abas de produtos, a peça de seleção da M-550 — sem Ações; a caixinha na
//    1ª coluna (a 1ª coluna de dados à esquerda com text-left); + Incluir branco depois do
//    Atualizar (desligado com "Só administrador" para os outros); à direita Selecionar todos |
//    lixeira | contador; clicar na linha abre o lápis (só administrador); o Atualizar limpa a
//    seleção. Os cliques de verdade estão em tests/cadastro-produtos-lote-m551.cjs.
//  - M-579: na Categoria de venda, incluir e excluir como no Estoque (a peça da M-550): sem a coluna
//    Ações; a caixinha de seleção na 1ª coluna; "+ Incluir" branco no lugar do "+ Novo cadastro"
//    (a mesma janela; quem não é administrador vê desligado com "Só administrador"); à direita
//    Selecionar todos | lixeira | "4 categorias · 0 selecionadas"; clicar na linha (fora das
//    caixinhas) abre o lápis; a lixeira vai num pedido só (POST /categorias-venda/excluir-varios,
//    "só conferir" para a janela e o lote com o `destino_id`). A janela e os cliques de verdade:
//    tests/cadastro-categoria-venda-lote-m579.cjs.
//  - M-551 + M-579 juntas: as sete sub-abas com a peça, cada uma com a sua (`selecoes`/`selecao` nas
//    seis de produtos, `selecaoVenda` na Categoria de venda); um só "+ Incluir" (abaComSelecao);
//    a caixinha da linha e o Atualizar pela peça da sub-aba aberta (selecaoDaAba); clicar na linha
//    abre o lápis nas sete (linhaAbre/abrirLinha); nenhuma com Ações nem "+ Novo cadastro". A
//    lixeira de um item (janela "excluir") ficou sem botão na tabela; as funções seguem testadas.
// Só dados FALSOS; nenhuma rede.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
const { renderToString } = require('vue/server-renderer')

const transpile = (source, module = ts.ModuleKind.CommonJS) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module },
}).outputText

const nav = {}
new Function('exports', 'require', transpile(fs.readFileSync(path.join(__dirname, '../lib/navGroups.ts'), 'utf8')))(nav, require)
// M-551: a peça de seleção da M-550 (composables/useSelecaoLote.ts), a de verdade.
const lote = {}
new Function('exports', 'require', transpile(fs.readFileSync(path.join(__dirname, '../composables/useSelecaoLote.ts'), 'utf8')))(
  lote,
  (nome) => (nome === 'vue' ? Vue : require(nome)),
)

// As sete sub-abas desta página (cinco na M-148; Produtos composição e Produtos modelo na M-208):
// caminho, nome e a chave do tipo das linhas.
// M-654 (08/12/2026): os nomes no padrão "tabela + o que é" (Estoque …, Venda categoria); os
// caminhos e as chaves dos tipos ficam.
// M-692 (10/12/2026): as sub-abas viraram grupos; o nome é Grupo › Aba (Estoque › Categoria, Venda ›
// Categoria). Caminhos, chaves e permissão ficam.
const SUBABAS = [
  ['produtos-categoria', 'Estoque › Categoria', 'categoria'],
  ['produtos-composicao', 'Estoque › Composição', 'composicao'],
  ['produtos-condicoes', 'Estoque › Condições', 'condicao'],
  ['produtos-cor', 'Estoque › Cor', 'cor'],
  ['produtos-modelo', 'Estoque › Modelo', 'modelo'],
  ['tag-envio', 'Estoque › Tag de envio', 'tag_envio'],
  ['categoria-venda', 'Venda › Categoria', 'categoria_venda'],
]
// As abas de dentro dos grupos, com o nome Grupo › Aba (a lista inteira ou só as que a pessoa vê).
const abasDosGrupos = (u) => (u ? nav.allowedTabs(nav.TABS_CADASTROS_GRUPO, u) : nav.TABS_CADASTROS_GRUPO)
  .flatMap((g) => (u ? nav.allowedTabs(g.abas, u) : g.abas).map((t) => ({ ...t, label: `${g.label} › ${t.label}` })))

// ---------------------------------------------------------------- sub-abas (M-148)
{
  // Produtos saiu da primeira fileira; as cinco sub-abas estão no grupo Cadastros, com a
  // permissão de antes (`cadastro_produtos`).
  assert.ok(!nav.TABS_CADASTROS.some((t) => t.label === 'Produtos' || t.to === '/cadastro-produtos'), 'fora da primeira fileira')
  for (const [rota, nome] of SUBABAS) {
    const aba = abasDosGrupos().find((t) => t.to === `/cadastros/${rota}`)
    assert.ok(aba, rota)
    assert.equal(aba.label, nome)
    assert.equal(aba.resource, 'cadastro_produtos', `${nome}: a permissão de Cadastros › Produtos`)
  }
  const ver = { role: 'user', permissions: { cadastro_produtos: { view: true } } }
  const nao = { role: 'user', permissions: { segmentos: { view: true }, cadastro: { view: true } } }
  const nomesDe = (u) => abasDosGrupos(u).map((t) => t.label)
  for (const [, nome] of SUBABAS) {
    assert.ok(nomesDe(ver).includes(nome))
    assert.ok(!nomesDe(nao).includes(nome), `${nome}: não abre para quem não via Cadastros › Produtos`)
    assert.ok(nomesDe({ role: 'admin' }).includes(nome))
  }
  const can = fs.readFileSync(path.join(__dirname, '../composables/useCan.ts'), 'utf8')
  assert.match(can, /\| 'cadastro_produtos'/)
  assert.match(can, /cadastro_produtos: 'Produtos — /)
  const perms = fs.readFileSync(path.join(__dirname, '../../api/app/schemas/permissions.py'), 'utf8')
  assert.match(perms, /"cadastro_produtos",/, 'mesmo recurso no servidor')
  // O endereço antigo leva a Produtos categoria.
  const cfg = fs.readFileSync(path.join(__dirname, '../nuxt.config.ts'), 'utf8')
  assert.ok(cfg.includes("'/cadastro-produtos': { redirect: '/cadastros/produtos-categoria' },"))
}

// ---------------------------------------------------------------- SFC
const filename = path.join(__dirname, '../pages/cadastro-produtos.vue')
const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
assert.deepEqual(errors, [])
const compiled = compileTemplate({ source: descriptor.template.content, filename, id: 'cad-prod' })
assert.deepEqual(compiled.errors, [])
new Function('exports', 'require', transpile(compiled.code))({}, require)
const tpl = descriptor.template.content
const script = descriptor.scriptSetup.content
{
  assert.match(script, /permission: \{ resource: 'cadastro_produtos', action: 'view' \}/)
  // M-148: uma página para as sub-abas (sete desde a M-208); o caminho diz qual.
  assert.match(script, /path: '\/cadastros\/:aba\(produtos-categoria\|produtos-composicao\|produtos-condicoes\|produtos-cor\|produtos-modelo\|tag-envio\|categoria-venda\)',/)
  // M-413: o topo de Cadastros (título "Cadastros", a 1ª fileira dentro dele) e a 2ª fileira no
  // lugar das outras fileiras; a página não põe mais RouteTabs nem PageHeader (o nome da sub-aba
  // não se repete).
  assert.match(tpl, /^\s*<div class="space-y-4 lg:-mb-\[3px\]">\s*(<!--[\s\S]*?-->\s*)?<CadastrosTopo>\s*<CadastrosSubAbas \/>/, 'o topo primeiro, com a 2ª fileira')
  assert.doesNotMatch(tpl, /<RouteTabs\b|<PageHeader\b/, 'sem RouteTabs nem PageHeader na página')
  assert.doesNotMatch(script, /const titulo\b|TABS_CADASTROS/, 'sem o título com o nome da sub-aba')
  const acoes = tpl.slice(tpl.indexOf('<template #barra>'), tpl.indexOf('</template>', tpl.indexOf('<template #barra>')))
  assert.ok(acoes.length > 0, 'a barra vai no slot do topo')
  // M-105: Excel | Atualizar | + Novo cadastro, todos no tamanho da barra da Tabela de Preços
  // (btn btn-sm h-7 py-0), cada um com a cor de antes. M-148: saiu o + Novo tipo.
  assert.doesNotMatch(acoes, /recarregar/, '"recarregar" virou "Atualizar"')
  assert.doesNotMatch(acoes, /<Button\b|text-sm|h-9/, 'nenhum botão grande na barra')
  assert.doesNotMatch(tpl, /\/> Novo tipo|novo-tipo|abrirTipo|renomear-tipo|data-janela="tipos"/, 'sem + Novo tipo nem a janela dele')
  assert.doesNotMatch(script, /\/api\/produto-cadastros\/tipos/, 'a tela não cria nem renomeia tipo')
  // M-106 junto: o Layout ▾ abre a barra (Layout | Excel | Atualizar | + Novo cadastro).
  // M-413: a barra são os botões antes do menu do Layout (o espaço e a quebra vêm do CadastrosTopo).
  // M-551: + Incluir nas seis sub-abas de produtos; M-579: na Categoria de venda também (juntas, um
  // só, nas sete; saiu o + Novo cadastro).
  const barra = acoes.slice(0, acoes.indexOf('<PopoverPortal>'))
  assert.ok(barra.length > 0)
  const ordem = ['Layout', '> Excel', '> Atualizar', '> Incluir'].map((t) => barra.indexOf(t))
  assert.ok(ordem.every((i, k) => i > 0 && (k === 0 || i > ordem[k - 1])), 'Layout, Excel, Atualizar, + Incluir')
  const botoes = [...barra.matchAll(/<button\b[^>]*>/g)].map((m) => m[0])
  assert.equal(botoes.length, 4, 'Layout, Excel, Atualizar e + Incluir (o menu do Layout fica fora da barra)')
  for (const b of botoes) assert.match(b, /class="btn btn-sm (btn-ghost |btn-primary )?h-7 py-0"/, 'btn btn-sm h-7 py-0')
  // M-551: + Incluir branco (sem btn-primary), nas seis sub-abas; para quem não é administrador,
  // desligado com a dica "Só administrador"; abre a janela do Novo cadastro. M-579: na Categoria de
  // venda também (abaComSelecao = as seis + a Categoria de venda).
  assert.match(barra, /<button\s+v-if="abaComSelecao"\s+type="button"\s+class="btn btn-sm h-7 py-0"\s+:disabled="!isAdmin"\s+:title="isAdmin \? undefined : 'Só administrador'"\s+data-acao="incluir"\s+@click="abrirCadastro\(\)"\s*>\s*<Plus class="size-4 mr-1" \/> Incluir\s*<\/button>/)
  assert.match(acoes, /<button\s+class="btn btn-sm h-7 py-0"\s+:disabled="!linhasDaAba\.length"\s+title="Baixar todas as informações desta tabela"\s+data-acao="excel"\s+@click="baixarExcel"\s*>\s*<Download class="h-4 w-4 mr-1" \/> Excel/, 'Excel como o da Tabela de Preços')
  assert.doesNotMatch(barra.slice(barra.indexOf('data-acao="excel"') - 200, barra.indexOf('data-acao="excel"')), /v-if/, 'Excel para quem vê a tela (como o Atualizar)')
  // M-413: Atualizar cheio na cor do tema (era sem fundo), com o mesmo efeito e o mesmo símbolo.
  // M-551: o Atualizar limpa a seleção antes de reler (atualizar = limpar + load). M-579: na
  // Categoria de venda também. Juntas: limpa a peça da sub-aba aberta (selecaoDaAba).
  assert.match(acoes, /<button class="btn btn-sm btn-primary h-7 py-0" :disabled="loading" data-acao="atualizar" @click="atualizar">\s*<RefreshCw[^>]*\/> Atualizar/, 'Atualizar cheio na cor do tema')
  assert.match(script, /async function atualizar\(\) \{\s*selecaoDaAba\.value\?\.limpar\(\)\s*await load\(\)\s*\}/)
  assert.match(script, /const selecaoDaAba = computed\(\(\) => selecao\.value \?\? \(abaEhVenda\.value \? selecaoVenda : null\)\)/)
  assert.equal((script.match(/async function atualizar\(/g) || []).length, 1, 'um Atualizar só')
  assert.doesNotMatch(acoes, /btn-ghost/)
  // M-551 + M-579: saiu o + Novo cadastro das sete sub-abas (o + Incluir abre a mesma janela).
  assert.doesNotMatch(tpl, /data-acao="novo-cadastro"/, 'sem + Novo cadastro')
  assert.equal((acoes.match(/data-acao="incluir"/g) || []).length, 1, 'um + Incluir só')
  // M-551: à direita, a peça da M-550 (Selecionar todos | lixeira | contador), terminando na borda
  // da tabela (48rem), com a confirmação de hoje da tag no slot da janela.
  assert.match(acoes, /<SelecaoLoteBarra v-if="selecao" :selecao="selecao" class="mr-\[max\(0px,calc\(100%_-_48rem\)\)\]">/)
  assert.ok(acoes.indexOf('<SelecaoLoteBarra') > acoes.indexOf('</PopoverRoot>'), 'a barra da direita depois dos botões')
  assert.match(tpl, /<SelecaoLoteResultado v-if="selecao" :selecao="selecao" class="max-w-3xl" \/>/)
  // M-579: à direita, a peça da Categoria de venda (Selecionar todos | lixeira | contador), também
  // terminando na borda direita da tabela (48rem), com o conteúdo da tela na janela; o fim da
  // lixeira embaixo da barra. Juntas: logo depois da peça das seis (só uma aparece por sub-aba).
  assert.match(tpl, /<\/SelecaoLoteBarra>\s*(<!--[\s\S]*?-->\s*)?<SelecaoLoteBarra v-if="abaEhVenda" :selecao="selecaoVenda" class="mr-\[max\(0px,calc\(100%_-_48rem\)\)\]">\s*<template #janela="\{ itens, detalhes \}">\s*<CategoriaVendaExcluirJanela v-model="destinoLote" :itens="itens" :detalhes="detalhes" \/>\s*<\/template>\s*<\/SelecaoLoteBarra>/)
  assert.match(tpl, /<SelecaoLoteResultado v-if="abaEhVenda" :selecao="selecaoVenda" class="max-w-3xl" \/>/)
  assert.ok(tpl.lastIndexOf('<SelecaoLoteResultado') < tpl.indexOf('<table'), 'o resultado acima da tabela')
  assert.match(script, /url: '\/api\/produto-cadastros\/categorias-venda\/excluir-varios',/)
  assert.match(script, /corpo: \(\) => \(\{ destino_id: destinoLote\.value \|\| null \}\)/)
  assert.match(script, /singular: 'categoria',\s*plural: 'categorias',\s*genero: 'a',/)
  assert.match(script, /pode: isAdmin,\s*dica: 'Só administrador',/)
  assert.match(script, /limparAo: \[subAba, filtrosDesmarcados\],/)
  assert.doesNotMatch(script, /extras:/, 'sem botões extras')
  // M-148: Nome | Ações; na Categoria de venda, Centro de custo | Nome | Ações. Sem Tabela nem Tipo.
  // M-208: a Estrutura entre Nome e Ações, só na Produtos composição.
  // M-323: "Obedece a margem mínima" entre Nome e Ações, só na Categoria de venda (abaComMargem).
  // M-361: "Cidade" entre Nome e Ações, só na Tag de envio (abaComCidade).
  // M-869: "Fornecedor" depois da Cidade, só na Tag de envio (abaComFornecedor).
  // M-551: a caixinha de seleção na frente (cabeçalho vazio) nas seis sub-abas de produtos; M-579:
  // na Categoria de venda também. Juntas: nas sete (abaComSelecao) e nenhuma com Ações.
  const thsTodos = [...tpl.matchAll(/<th\b[^>]*>([^<]*)<\/th>/g)]
  // M-1103: a coluna diz "Parceiro". M-1106: "Empresa pagadora" depois dele (abaComEmpresa).
  assert.deepEqual(thsTodos.map((m) => m[1]), ['', 'Centro de custo', 'Nome', 'Cidade', 'Parceiro', 'Empresa pagadora', 'Obedece a margem mínima', 'Estrutura'])
  assert.match(thsTodos[0][0], /^<th v-if="abaComSelecao" class="h-6 px-2 py-0 align-middle whitespace-nowrap w-8" aria-label="Seleção"><\/th>$/)
  assert.match(script, /const abaComSelecao = computed\(\(\) => abaComLote\.value \|\| abaEhVenda\.value\)/)
  const ths = thsTodos.slice(1)
  assert.match(ths[0][0], /<th\s+v-if="abaComCentro"/, 'Centro de custo só na Categoria de venda, na Produtos categoria (M-203), na Produtos composição e na Produtos modelo (M-208)')
  assert.match(ths[2][0], /<th v-if="abaComCidade" class="h-6 px-1 py-0 align-middle whitespace-nowrap">/, 'M-361: Cidade no centro, sem largura própria')
  assert.match(ths[3][0], /<th v-if="abaComFornecedor" class="h-6 px-1 py-0 align-middle whitespace-nowrap">/, 'M-869: Fornecedor no centro, sem largura própria')
  assert.match(ths[4][0], /<th v-if="abaComEmpresa" class="h-6 px-1 py-0 align-middle whitespace-nowrap">/, 'M-1106: Empresa pagadora no centro, sem largura própria')
  assert.match(script, /const abaComEmpresa = abaComFornecedor\n/, 'M-1106: a mesma tabela do Parceiro')
  assert.match(script, /\(abaComFornecedor\.value \? 1 : 0\) \+\s*\(abaComEmpresa\.value \? 1 : 0\) \+/, 'M-1106: o colspan conta a coluna')
  assert.match(ths[5][0], /<th v-if="abaComMargem" class="h-6 px-1 py-0 align-middle whitespace-nowrap w-\[190px\]"/, 'M-323: 190px, numa linha só')
  assert.match(ths[6][0], /<th v-if="abaComEstrutura"/, 'Estrutura só na Produtos composição (M-208)')
  assert.doesNotMatch(tpl, />Ações<\/th>|data-coluna="acoes"/, 'M-551 + M-579: sem Ações em nenhuma sub-aba')
  // M-241 (02/12/2026): cabeçalho da .tabela-padrao (globals.css: 11px/700 na cor do tema, no
  // centro e a 1ª coluna à esquerda); no <th> só a altura de 24px, o recuo e a largura de antes,
  // sem fundo, letra, borda nem alinhamento próprios.
  assert.match(tpl, /<thead class="sticky top-0 z-10">/, 'thead sem fundo próprio')
  // M-551: com a caixinha na frente, a 1ª coluna de dados (Centro de custo; sem ele, o Nome) traz
  // o text-left (a .tabela-padrao só põe à esquerda a 1ª célula da linha); nenhuma outra alinha.
  for (const m of thsTodos) {
    assert.match(m[0], /class="h-6 (px-[12] )?py-0 align-middle whitespace-nowrap\b/, `th 24px: ${m[1]}`)
    assert.doesNotMatch(m[0], /\bborder\b|border-[blr]\b|bg-muted|bg-background|py-2|text-\[11px\]|font-semibold|text-center/, `th sem borda, fundo, letra nem alinhamento: ${m[1]}`)
  }
  for (const m of ths.slice(2)) assert.doesNotMatch(m[0], /text-left/, `no centro: ${m[1]}`)
  assert.match(ths[0][0], /class="h-6 px-2 py-0 align-middle whitespace-nowrap w-48"\s+:class="\{ 'text-left': abaComSelecao \}"/, 'Centro de custo: 1ª coluna de dados, recuo de 8px (largura de antes); à esquerda com a caixinha na frente')
  assert.match(ths[1][0], /:class="abaComCentro \? 'px-1' : 'px-2 text-left'"/, 'Nome: sem Centro de custo, é a 1ª coluna de dados (px-2, à esquerda)')
  assert.match(ths[6][0], /class="h-6 px-1 py-0 align-middle whitespace-nowrap"/, 'Estrutura')
  // A moldura: uma só, por fora (0,75px, raio 4px); a largura não muda (max-w-3xl). M-413: rola por
  // dentro (cabeçalho parado) só a partir de 1024px, até 100vh − 340px (M-692; eram 290) e nunca menos de 240px.
  assert.match(tpl, /<div class="rounded border-\[0\.75px\] overflow-x-auto lg:overflow-auto lg:max-h-\[max\(240px,calc\(100vh-340px\)\)\] max-w-3xl">\s*<table class="tabela-padrao w-full text-sm border-collapse">/)
  assert.doesNotMatch(tpl, /100vh-220px/, 'saiu a altura de antes')
  assert.doesNotMatch(tpl, /rounded-lg overflow-auto/, 'saiu o rounded-lg')
  // M-106: as linhas da tela são as que passam nos filtros do Layout.
  const iLinha = tpl.search(/<tr\s+v-for="c in cadastrosVisiveis"/)
  const linha = tpl.slice(iLinha, tpl.indexOf('</tr>', iLinha))
  assert.ok(linha.length > 0, 'linhas vêm de cadastrosVisiveis')
  {
    const iLayout = acoes.indexOf('data-acao="layout"')
    assert.ok(iLayout > 0 && iLayout < acoes.indexOf('data-acao="excel"') && iLayout < acoes.indexOf('data-acao="atualizar"'), 'Layout | Excel | Atualizar | Novo cadastro (M-105 + M-106)')
    // M-241 (02/12/2026): filtro ligado CHEIO na cor da aba ativa (fundo e borda --primary, letra
    // --primary-foreground), não mais só a borda azul.
    assert.match(acoes, /<button\s+type="button"\s+class="btn btn-sm h-7 py-0"\s+:class="\{ 'border-primary bg-primary text-primary-foreground hover:bg-primary\/90 hover:text-primary-foreground': filtroLigado \}"\s+data-acao="layout"\s*>\s*Layout\s*<ChevronDown class="h-3 w-3 ml-1" \/>\s*<\/button>/)
    assert.doesNotMatch(acoes, /border-blue-400/)
    // M-413: sem âncora (o próprio botão Layout) e alinhado à esquerda dele, sem sair da tela.
    assert.doesNotMatch(tpl, /PopoverAnchor/, 'menu preso no botão Layout')
    assert.doesNotMatch(script, /PopoverAnchor/)
    assert.match(acoes, /side="bottom"\s+align="start"\s+:side-offset="4"\s+:collision-padding="8"\s+data-menu-layout/, 'alinhado à esquerda do botão')
    assert.doesNotMatch(acoes, /align="end"/)
    assert.match(acoes, /data-menu-layout[\s\S]{0,40}class="z-\[70\] max-w-\[calc\(100vw-16px\)\][^"]*rounded-md border bg-background p-2 shadow-lg"/)
    assert.match(acoes, /class="flex flex-col gap-3 sm:flex-row"/, 'sem largura, um embaixo do outro')
    assert.match(acoes, /class="px-1 pb-1 text-\[11px\] font-semibold">\{\{ f\.titulo \}\}/)
    // M-241: Marcar todas · Limpar na cor do tema (text-primary = --tema-texto), não no azul fixo.
    assert.equal((acoes.match(/class="text-primary hover:underline"/g) || []).length, 2, 'Marcar todas · Limpar na cor do tema')
    assert.doesNotMatch(acoes, /rgb\(36,99,235\)/)
    assert.match(acoes, /class="max-h-60 overflow-y-auto border-t pt-1"/, 'lista com rolagem própria')
    assert.match(acoes, /text-xs font-normal[\s\S]{0,200}type="checkbox"\s+class="size-4 shrink-0 accent-primary"/, 'caixinha na cor do tema')
    assert.match(tpl, /<tr v-else-if="!cadastrosVisiveis\.length"[^>]*>\s*<td :colspan="colunas"[^>]*>Nenhum cadastro com esses filtros\.<\/td>/)
  }
  // Sub-aba vazia (ex.: Produtos cor, 0 em 28/11/2026): "Nenhum cadastro."
  assert.match(tpl, /<tr v-else-if="!linhasDaAba\.length">\s*<td :colspan="colunas"[^>]*>Nenhum cadastro\.<\/td>/)
  assert.doesNotMatch(tpl, /colspan="\d+"/, 'o número de colunas vem da sub-aba')
  // M-209: linhas de 34px; células sem borda (sem linha vertical). M-241: o traço horizontal e o
  // hover são os da .tabela-padrao (saíram o border-t e o hover próprio).
  assert.match(linha, /<tr\s+v-for="c in cadastrosVisiveis"\s+:key="c\.id"\s+class="h-\[34px\]"/, 'linhas de 34px')
  // M-551: nas seis sub-abas de produtos, clicar na linha (não na caixinha) abre o lápis, só para o
  // administrador (linhaAbre); pelo teclado, Tab e Enter. M-579: na Categoria de venda também (a
  // caixinha da margem mínima também não abre). Juntas: nas sete (abaComSelecao).
  assert.match(linha, /:class="\{ 'cursor-pointer': linhaAbre \}"\s+:tabindex="linhaAbre \? 0 : undefined"\s+:data-cadastro="c\.nome"\s+@click="abrirLinha\(c\)"\s+@keydown\.enter\.self="abrirLinha\(c\)"\s*>/)
  assert.match(script, /const linhaAbre = computed\(\(\) => abaComSelecao\.value && isAdmin\.value\)/)
  assert.doesNotMatch(script, /linhaEdita|clicarLinha/, 'um clique na linha só (o da M-551 vale para as sete)')
  const tdsTodos = [...linha.matchAll(/<td\b[^>]*>/g)].map((m) => m[0])
  assert.equal(tdsTodos.length, 8, 'Seleção | Centro de custo | Nome | Cidade | Fornecedor | Empresa pagadora | Obedece a margem mínima | Estrutura (sem Ações)')
  for (const td of tdsTodos) assert.doesNotMatch(td, /\bborder\b|border-border/, `célula sem borda: ${td}`)
  // M-551 + M-579: a caixinha da peça da sub-aba aberta (SelecaoLoteCaixa) na 1ª coluna, no centro;
  // o clique nela não abre.
  assert.equal(tdsTodos[0], '<td v-if="selecaoDaAba" class="px-2 py-1 text-center" data-coluna="selecao" @click.stop>')
  assert.match(linha, /data-coluna="selecao" @click\.stop>\s*<SelecaoLoteCaixa :selecao="selecaoDaAba" :item="c" \/>\s*<\/td>/)
  const tds = tdsTodos.slice(1)
  assert.match(tds[0], /class="px-2 py-1" :class="\{ 'text-left': abaComSelecao \}"/, 'Centro de custo: 1ª coluna de dados, recuo de 8px; à esquerda com a caixinha na frente')
  assert.match(tds[1], /class="py-1"\s+:class="\[abaComCentro \? 'px-1' : 'px-2 text-left', \{ 'text-muted-foreground': c\.ativa === false \}\]"/, 'Nome: a letra da classe comum; sem Centro, à esquerda; inativa segue cinza')
  assert.doesNotMatch(linha, /font-medium|text-xs|font-mono/, 'células 12px/400 na letra do sistema')
  assert.equal((linha.match(/text-center/g) || []).length, 1, 'só a caixinha no centro por conta própria')
  assert.equal((linha.match(/text-left/g) || []).length, 2, 'só a 1ª coluna de dados à esquerda')
  assert.match(tds[2], /<td v-if="abaComCidade" class="px-1 py-1" data-coluna="cidade">/, 'M-361: Cidade no centro')
  assert.match(linha, /<td v-if="abaComCidade" class="px-1 py-1" data-coluna="cidade">\{\{ c\.cidade \|\| '—' \}\}<\/td>/, 'M-361: vazia, "—"')
  assert.match(linha, /<td v-if="abaComFornecedor" class="px-1 py-1" data-coluna="fornecedor">\{\{ c\.fornecedor_nome \|\| '—' \}\}<\/td>/, 'M-869: Fornecedor depois da Cidade; vazio, "—"')
  assert.match(tds[3], /<td v-if="abaComFornecedor" class="px-1 py-1" data-coluna="fornecedor">/, 'M-869: Fornecedor no centro')
  assert.match(tds[4], /<td v-if="abaComEmpresa" class="px-1 py-1" data-coluna="empresa">/, 'M-1106: Empresa pagadora no centro')
  assert.match(linha, /<td v-if="abaComEmpresa" class="px-1 py-1" data-coluna="empresa">\{\{ c\.empresa_nome \|\| '—' \}\}<\/td>/, 'M-1106: depois do Parceiro; vazia, "—"')
  assert.match(tds[5], /<td v-if="abaComMargem" class="px-1 py-1" data-coluna="margem-minima" @click\.stop>/, 'M-323: Obedece a margem mínima (M-579: não abre o lápis)')
  assert.match(tds[6], /class="px-1 py-1"/, 'Estrutura')
  assert.doesNotMatch(linha, /data-coluna="acoes"|<Pencil|<Trash2|pedirExclusao/, 'M-551 + M-579: sem lápis e lixeira na linha')
  // M-323: a caixinha de 16px na cor do tema, pelo valor (nunca pelo nome); "—" sem valor; travada
  // para quem não é administrador e enquanto grava; sem dica (title).
  {
    const cel = linha.slice(linha.indexOf('data-coluna="margem-minima"'), linha.indexOf('</td>', linha.indexOf('data-coluna="margem-minima"')))
    assert.match(cel, /<input\s+v-if="typeof c\.obedece_margem_minima === 'boolean'"\s+type="checkbox"\s+class="size-4 align-middle accent-primary"\s+:checked="c\.obedece_margem_minima"\s+:disabled="margemTravada"/)
    assert.match(cel, /@change="alternarMargem\(c, \$event\)"/)
    assert.match(cel, /<template v-else>—<\/template>/)
    assert.doesNotMatch(cel, /title=|c\.nome ===|v-if="c\.ativa/, 'sem dica; não olha o nome nem a marca inativa')
  }
  assert.match(linha, /<td v-if="abaComCentro"[^>]*data-coluna="centro">\{\{ c\.centro_custo \|\| '—' \}\}<\/td>/, 'o nome do centro ("Celular"), na Categoria de venda e na Produtos categoria')
  // M-208: a Estrutura; vazia, "—". M-241: na letra do sistema (sem mono).
  assert.match(linha, /<td v-if="abaComEstrutura" class="px-1 py-1" data-coluna="estrutura">\{\{ c\.estrutura \|\| '—' \}\}<\/td>/)
  assert.doesNotMatch(linha, /c\.tabela|c\.tipo_nome|podeMexer|so-ver/, 'sem Tabela, Tipo e o "—" do Tipo de conta')
  assert.match(linha, /\{ 'text-muted-foreground': c\.ativa === false \}\]"[\s\S]*v-if="c\.ativa === false"[\s\S]*>inativa<\/span>/)
  const ordemCols = ['data-coluna="selecao"', "{{ c.centro_custo || '—' }}", '{{ c.nome }}', 'data-coluna="cidade"', 'data-coluna="margem-minima"', "{{ c.estrutura || '—' }}"].map((t) => linha.indexOf(t))
  assert.ok(ordemCols.every((i, k) => i > 0 && (k === 0 || i > ordemCols[k - 1])), 'Seleção | Centro de custo | Nome | Cidade | Obedece a margem mínima | Estrutura')
  // M-579: a lixeira de antes (janela "excluir") sem os textos da Categoria de venda (M-90/M-91),
  // que passaram para a janela da peça. M-551 + M-579: nenhuma sub-aba a abre mais pela tabela (sem
  // Ações); as funções seguem como estavam.
  assert.doesNotMatch(tpl, /precisaDestino|escolherDestino|textosDoMeio|Transferir e excluir|data-aviso="do-meio"/)
  assert.match(script, /function rotaDe\(c: Cadastro\): string \{\s*return `\/api\/produto-cadastros\/\$\{c\.id\}`\s*\}/, 'a lixeira de um item não vai mais à rota da Categoria de venda')
  assert.match(script, /await api\(`\$\{rotaDe\(excluindo\.value\)\}\?confirmar=true`, \{ method: 'DELETE' \}\)/, 'a lixeira das outras sub-abas como antes')
  // M-361: a janela — o campo Cidade embaixo do Nome, só na Tag de envio, com a mesma letra e
  // altura do Nome, opcional (sem asterisco), até 60 letras.
  {
    const iCidade = tpl.indexOf('data-campo="cadastro-cidade"')
    const iNomeCampo = tpl.indexOf('data-campo="cadastro-nome"')
    assert.ok(iCidade > iNomeCampo, 'Nome | Cidade')
    assert.ok(iCidade < tpl.indexOf('data-campo="cadastro-margem"'), 'logo embaixo do Nome')
    // M-869: o Fornecedor embaixo da Cidade — uma lista (não se digita nome), com a opção vazia.
    const iForn = tpl.indexOf('data-campo="cadastro-fornecedor"')
    assert.ok(iForn > iCidade && iForn < tpl.indexOf('data-campo="cadastro-margem"'), 'Cidade | Fornecedor')
    const blocoF = tpl.slice(tpl.lastIndexOf('<label', iForn), tpl.indexOf('</label>', iForn))
    assert.match(blocoF, /<label v-if="cadComFornecedor" class="block text-xs text-muted-foreground">\s*Parceiro\s*<select\s+v-model="cadFornecedor"/)
    assert.match(blocoF, /<option value="">— sem parceiro —<\/option>\s*<option v-for="f in fornecedoresDoCampo" :key="f\.id" :value="f\.id">\{\{ f\.nome \}\}<\/option>/)
    assert.doesNotMatch(blocoF, /<input/, 'sem nome digitado')
    // M-1106: a Empresa pagadora logo embaixo do Parceiro, como na Equipe: a lista com o "—".
    const iEmp = tpl.indexOf('data-campo="cadastro-empresa"')
    assert.ok(iEmp > iForn && iEmp < tpl.indexOf('data-campo="cadastro-margem"'), 'Parceiro | Empresa pagadora')
    const blocoE = tpl.slice(tpl.lastIndexOf('<label', iEmp), tpl.indexOf('</label>', iEmp))
    assert.match(blocoE, /<label v-if="cadComFornecedor" class="block text-xs text-muted-foreground">\s*Empresa pagadora\s*<select\s+v-model="cadEmpresa"/)
    assert.match(blocoE, /<option value="">—<\/option>\s*<option v-for="e in empresasDoCampo" :key="e\.id" :value="e\.id">\{\{ e\.nome \}\}<\/option>/)
    const bloco = tpl.slice(tpl.lastIndexOf('<label', iCidade), tpl.indexOf('</label>', iCidade))
    assert.match(bloco, /<label v-if="cadComCidade" class="block text-xs text-muted-foreground">\s*Cidade\s*<input/, 'sem asterisco')
    assert.match(bloco, /v-model="cadCidade"\s+type="text"\s+maxlength="60"/)
    const classeDe = (i) => /class="([^"]*)"/.exec(tpl.slice(tpl.lastIndexOf('<input', i), i))[1]
    assert.equal(classeDe(iCidade), classeDe(iNomeCampo), 'a mesma letra e altura do Nome')
  }
  // M-323: a janela — abaixo do Nome, a caixinha "Obedece a margem mínima" (Novo: marcada e
  // travada, com *; lápis: v-model, sem *), com a frase de cada uma em 11px cinza.
  {
    const iMargem = tpl.indexOf('data-campo="cadastro-margem"')
    assert.ok(iMargem > tpl.indexOf('data-campo="cadastro-nome"'), 'Nome | Obedece a margem mínima')
    const bloco = tpl.slice(tpl.lastIndexOf('<div', iMargem), tpl.indexOf('</div>', iMargem))
    assert.match(bloco, /<div v-if="cadComMargem" data-campo="cadastro-margem">/)
    assert.match(bloco, /<label class="flex items-center gap-2 text-xs text-muted-foreground">/, '12px')
    assert.match(bloco, /<input\s+v-if="cadEditando"\s+v-model="cadMargem"\s+type="checkbox"\s+class="size-4 accent-primary"/, 'lápis: destravada')
    assert.match(bloco, /<input\s+v-else\s+type="checkbox"\s+class="size-4 accent-primary"\s+checked\s+disabled/, 'Novo: marcada e travada')
    assert.match(bloco, /cadEditando \? 'Obedece a margem mínima' : 'Obedece a margem mínima \*'/)
    assert.match(bloco, /<p class="mt-1 text-\[11px\] text-muted-foreground" data-aviso="margem-minima">/, '11px cinza')
    // M-536 (06/12/2026): a dica que já existia ganha, no fim, a regra da M-497/M-506.
    const FIM = ' Marcada: o pedido usa a Margem mínima da conta. Desmarcada: o item é liberado no pedido com margem a partir de 0%; abaixo de 0% fica Pendente na tela Margem.'
    assert.ok(bloco.includes(`'Desmarcada: a categoria pode vender abaixo da margem mínima e não entra no Custo total das contas.${FIM}'`))
    assert.ok(bloco.includes(`'Toda categoria nova obedece. Depois de criada, desmarque na tabela se ela puder vender abaixo da margem mínima.${FIM}'`))
    assert.equal((bloco.match(/data-aviso="margem-minima"/g) || []).length, 1, 'nenhuma dica nova')
  }
  // M-148: a janela, sem o menu Tabela. Produtos: Tipo (tiposDoMenu) e Nome. Categoria de venda:
  // Centro de custo (menu no Novo cadastro, travado no lápis) e Nome.
  assert.doesNotMatch(tpl, /data-campo="cadastro-tabela|cadTabela|tabelasDoMenu/, 'saiu o menu Tabela')
  assert.match(tpl, /<template v-if="cadEhVenda">\s*<label v-if="cadEditando"[\s\S]{0,80}Centro de custo[\s\S]{0,80}:value="cadEditando\.centro_custo \|\| '—'"[\s\S]{0,60}disabled[\s\S]{0,200}data-campo="cadastro-centro-fixo"/)
  assert.match(tpl, /<label v-else[\s\S]{0,80}Centro de custo[\s\S]{0,60}<select[\s\S]{0,40}v-model="cadCentro"[\s\S]{0,200}data-campo="cadastro-centro"[\s\S]{0,80}— escolha —[\s\S]{0,80}v-for="r in centrosDoMenu"[^>]*>\{\{ r\.nome \}\}/)
  assert.match(tpl, /<\/template>\s*<label v-else[\s\S]{0,80}Tipo[\s\S]{0,60}<select[\s\S]{0,40}v-model="cadTipo"[\s\S]{0,200}data-campo="cadastro-tipo"\s+@change="lerListasDaTag"[\s\S]{0,60}v-for="t in tiposDaJanela"/)
  assert.match(script, /function lerListasDaTag\(\) \{\s*void lerFornecedores\(\)\s*void lerEmpresas\(\)\s*\}/, "M-1106: o Tipo trocado lê as duas listas da Tag de envio")
  // M-208: o exemplo do Nome segue o tipo da janela.
  assert.match(tpl, /:placeholder="exemploNome"\s+class="[^"]*"\s+data-campo="cadastro-nome"/)
  assert.match(script, /if \(cadEhVenda\.value\) return 'ex\.: Acessórios'[\s\S]{0,80}return 'ex\.: Kit 1'[\s\S]{0,80}return 'ex\.: M1 Listrada'\s*return 'ex\.: \.sp ou Celular'/)
  // M-203: no tipo Categoria, Centro de custo entre Tipo e Nome (menu no Novo cadastro, travado no
  // lápis, como o da Categoria de venda); no lápis da Categoria o Tipo também fica travado.
  // M-208: o mesmo na Composição e no Modelo (cadTemCentro).
  assert.match(tpl, /:disabled="!!cadEditando && cadTemCentro"\s+data-campo="cadastro-tipo"/)
  assert.match(tpl, /<template v-if="cadTemCentro">\s*(<!--[\s\S]*?-->\s*)?<label v-if="cadEditando"[\s\S]{0,80}Centro de custo[\s\S]{0,80}:value="cadEditando\.centro_custo \|\| '—'"[\s\S]{0,60}disabled[\s\S]{0,200}data-campo="cadastro-categoria-centro-fixo"/)
  assert.match(tpl, /<label v-else[\s\S]{0,80}Centro de custo[\s\S]{0,60}<select[\s\S]{0,40}v-model="cadCentro"[\s\S]{0,200}data-campo="cadastro-categoria-centro"[\s\S]{0,80}— escolha —[\s\S]{0,80}v-for="r in centrosDaCategoria"[^>]*>\{\{ r\.nome \}\}/)
  const iTipo = tpl.indexOf('data-campo="cadastro-tipo"')
  const iCentroCat = tpl.indexOf('data-campo="cadastro-categoria-centro"')
  const iNome = tpl.indexOf('data-campo="cadastro-nome"')
  assert.ok(iTipo > 0 && iTipo < iCentroCat && iCentroCat < iNome, 'Tipo | Centro de custo | Nome')
  // M-208: a Estrutura depois do Nome, só na Composição (texto livre, exemplo "ex.: +a001").
  const iEstrutura = tpl.indexOf('data-campo="cadastro-estrutura"')
  assert.ok(iEstrutura > iNome, 'Nome | Estrutura')
  assert.match(tpl, /<label v-if="cadEhComposicao"[^>]*>\s*Estrutura\s*<input\s+v-model="cadEstrutura"\s+type="text"\s+maxlength="120"\s+placeholder="ex\.: \+a001"[\s\S]{0,120}data-campo="cadastro-estrutura"/)
}

// ---------------------------------------------------------------- script setup com api falso
const pageScript = script.replace(/^import[\s\S]*?from\s+'[^']+'\s*$/gm, '')
// M-579: a peça da M-550 de verdade (a seleção e a rota de lote): a `lote` lá de cima (M-551).
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor
const factory = new AsyncFunction(
  'ref', 'computed', 'definePageMeta', 'useApi', 'useAuthStore', 'useRoute', 'TABS_CADASTROS', 'TABS_CADASTROS_GRUPO', 'isoToday',
  'detalheTextoLote', 'numeroLote', 'rotaDeLote', 'useSelecaoLote',
  transpile(pageScript, ts.ModuleKind.ESNext) + `\nreturn {
    selecao, selecoes, abaComLote, linhaAbre, abrirLinha, atualizar, fraseLote, confirmacaoTag, nomeLote,
    tipos, cadastros, error, load, isAdmin, linhasExcel, baixarExcel,
    subAba, abaEhVenda, abaComCentro, linhasDaAba, colunas, cadEhCategoria, centrosDaCategoria,
    abaComEstrutura, cadTemCentro, cadEhComposicao, cadEstrutura, exemploNome,
    cadAberto, cadTipo, cadNome, cadErro, cadAviso, abrirCadastro, salvarCadastro,
    excluindo, excluirUso, excluirErro, pedirExclusao, confirmarExclusao,
    centros, cadCentro, cadEhVenda, tiposDoMenu, tiposDaJanela, centrosDoMenu, cadEditando,
    selecaoVenda, destinoLote, selecaoDaAba, abaComSelecao,
    FILTROS_LAYOUT, opcoesFiltro, marcado, alternarFiltro, marcarFiltro, filtroLigado, cadastrosVisiveis,
    margemNoServidor, abaComMargem, margemSalvando, margemTravada, alternarMargem,
    cadMargem, cadMargemInicial, cadComMargem, fecharCadastro,
    tagComCidade, abaComCidade, cadComCidade, cadCidade,
    tagComFornecedor, abaComFornecedor, cadComFornecedor, cadFornecedor, fornecedoresDoCampo,
    abaComEmpresa, cadEmpresa, empresasDoCampo,
  }`,
)

// Como o servidor manda: os tipos em A–Z (mais Tipo de conta no fim), um tipo feito à mão no
// "+ Novo tipo" de antes (sem chave), as linhas por tipo e nome e as Categorias de venda na ordem
// das colunas de margem/frete de cada centro (não em A–Z).
const TIPOS = [
  { id: 't1', nome: 'Categoria', chave: 'categoria', tabela: 'Produtos 2' },
  { id: 'tv', nome: 'Categoria de venda', chave: 'categoria_venda', tabela: 'Contas' },
  { id: 'tcomp', nome: 'Composição', chave: 'composicao', tabela: 'Produtos 2' },
  { id: 'tcond', nome: 'Condição', chave: 'condicao', tabela: 'Produtos 2' },
  { id: 'tcor', nome: 'Cor', chave: 'cor', tabela: 'Produtos 2' },
  { id: 'tmao', nome: 'Material', chave: null, tabela: 'Produtos 2' },
  { id: 'tmod', nome: 'Modelo', chave: 'modelo', tabela: 'Produtos 2' },
  { id: 't2', nome: 'Tag de envio', chave: 'tag_envio', tabela: 'Produtos 2' },
  { id: 'tc', nome: 'Tipo de conta', chave: 'tipo_conta', tabela: 'Cadastros › Contas' },
]
const cad = (id, tipo_id, tipo_nome, tipo_chave, nome, over = {}) => ({ id, tipo_id, tipo_nome, tipo_chave, nome, tabela: 'Produtos 2', ...over })
const venda = (id, nome, centro, over = {}) =>
  cad(id, 'tv', 'Categoria de venda', 'categoria_venda', nome, { centro_custo: centro, ativa: true, tabela: `Contas ${centro}`, ...over })
// M-208: Composição e Modelo, com o centro (id e nome) e, na Composição, a estrutura.
const CENTRO_ID = { Celular: 'r-cel', Mala: 'r-mala' }
const comp = (id, nome, centro, estrutura) =>
  cad(id, 'tcomp', 'Composição', 'composicao', nome, { centro_custo: centro, centro_custo_id: CENTRO_ID[centro], estrutura })
const modelo = (id, nome, centro) =>
  cad(id, 'tmod', 'Modelo', 'modelo', nome, { centro_custo: centro, centro_custo_id: CENTRO_ID[centro], estrutura: null })
const CADS = [
  cad('c1', 't1', 'Categoria', 'categoria', 'Celular'),
  cad('c3', 't1', 'Categoria', 'categoria', 'acessórios'),
  venda('s3', 'Regular', 'Mala'),
  venda('s2', 'Queima de estoque', 'Mala', { ativa: false }),
  venda('s1', 'Apple', 'Celular'),
  venda('s4', 'Diversos', 'Celular'),
  cad('q1', 'tcond', 'Condição', 'condicao', 'Salvado'),
  cad('q0', 'tcond', 'Condição', 'condicao', 'Avulso'),
  cad('m1', 'tmao', 'Material', null, 'Couro'),
  cad('c2', 't2', 'Tag de envio', 'tag_envio', '.sp'),
  cad('c4', 't2', 'Tag de envio', 'tag_envio', '.rj'),
  cad('r-cel', 'tc', 'Tipo de conta', 'tipo_conta', 'Celular', { tabela: 'Cadastros › Contas' }),
  // M-208: fora de ordem de propósito (a tela põe o número na ordem: Kit 2 antes de Kit 10).
  comp('p9', 'Kit 1', 'Mala', null),
  comp('p3', 'Kit 10', 'Celular', '+a003+a019+a020'),
  comp('p2', 'Kit 2', 'Celular', '+a003'),
  comp('p1', 'Kit 1', 'Celular', '+a001'),
  modelo('o3', 'P1 Brilho Listrada', 'Mala'),
  modelo('o2', 'ME1 Executivo', 'Mala'),
  modelo('o4', 'M6 Sorriso', 'Mala'),
  modelo('o1', 'M1 Listrada', 'Mala'),
]
const CENTROS = [
  { id: 'r-mala', nome: 'Mala', aceita_categoria: true, tabela: 'Contas Mala' },
  { id: 'r-cel', nome: 'Celular', aceita_categoria: true, tabela: 'Contas Celular' },
  { id: 'cc-brinq', nome: 'Brinquedos', aceita_categoria: false, tabela: null },
]
const erro = (status, detail) => Object.assign(new Error(String(status)), { data: { detail } })
const linhaDe = (id) => CADS.find((c) => c.id === id)

async function pagina({ role = 'admin', aba = 'produtos-categoria', respostas = {} } = {}) {
  const calls = []
  const api = (url, opts = {}) => {
    calls.push({ url, method: opts.method || 'GET', body: opts.body })
    const r = respostas[`${opts.method || 'GET'} ${url}`]
    if (typeof r === 'function') return r(opts)
    if (r instanceof Error) return Promise.reject(r)
    if (r !== undefined) return Promise.resolve(r)
    if (url === '/api/produto-cadastros') return Promise.resolve({ tipos: TIPOS, cadastros: CADS, centros_custo: CENTROS })
    return Promise.resolve({})
  }
  const p = await factory(
    Vue.ref, Vue.computed, () => {}, () => ({ api }), () => ({ user: { role } }), () => ({ params: { aba } }),
    [], nav.TABS_CADASTROS_GRUPO, () => '2026-11-28',
    lote.detalheTextoLote, lote.numeroLote, lote.rotaDeLote, lote.useSelecaoLote,
  )
  return { p, calls }
}

// M-209: o HTML de verdade — o <script setup> e o template desta página compilados, num app SSR
// com o api falso, os ícones e o reka-ui de mentira e os componentes do Nuxt como caixas vazias.
const paginaSfc = (() => {
  const sc = compileScript(descriptor, { id: 'cad-prod-ssr' })
  const tp = compileTemplate({ source: tpl, filename, id: 'cad-prod-ssr', compilerOptions: { isTS: true, bindingMetadata: sc.bindings } })
  assert.deepEqual(tp.errors, [])
  const vazio = (nome) => ({ name: nome, inheritAttrs: false, setup: (_, { slots }) => () => Vue.h('span', { 'data-stub': nome }, slots.default?.()) })
  const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
  const reka = new Proxy({}, { get: (_, nome) => (nome === 'PopoverPortal' ? { render: () => null } : vazio(String(nome))) })
  const requerer = (nome) => {
    if (nome === 'vue') return Vue
    if (nome === 'lucide-vue-next') return icones
    if (nome === 'reka-ui') return reka
    if (nome === '~/lib/navGroups') return nav
    if (nome === '~/lib/date') return { isoToday: () => '2026-12-01' }
    if (nome === '~/composables/useSelecaoLote') return lote // M-551 + M-579: a peça da M-550
    throw new Error(`import inesperado: ${nome}`)
  }
  const tmod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(tp.code))(requerer, tmod, tmod.exports)
  const componente = (nome) => {
    const arq = path.join(__dirname, `../components/${nome}.vue`)
    const { descriptor: d, errors: e } = parse(fs.readFileSync(arq, 'utf8'), { filename: arq })
    assert.deepEqual(e, [])
    const s = compileScript(d, { id: nome, inlineTemplate: true })
    const m = { exports: {} }
    new Function('require', 'module', 'exports', transpile(s.content))(requerer, m, m.exports)
    return m.exports.default
  }
  // M-413: o CadastrosTopo DE VERDADE (não uma caixa vazia): o título, as fileiras e a barra.
  const topo = componente('CadastrosTopo')
  // M-579: a peça da M-550 e a janela da Categoria de venda, de verdade.
  const pecas = Object.fromEntries(
    ['SelecaoLoteBarra', 'SelecaoLoteCaixa', 'SelecaoLoteResultado', 'CategoriaVendaExcluirJanela'].map((n) => [n, componente(n)]),
  )
  return { codigo: transpile(sc.content), requerer, render: tmod.exports.render, vazio, topo, pecas }
})()

async function paginaHtml({ aba, role = 'admin', extra = [], comCidade = false } = {}) {
  // M-361: `comCidade` = o servidor que já guarda a Cidade da Tag de envio (tag_com_cidade).
  const api = (url) => Promise.resolve(url === '/api/produto-cadastros'
    ? { tipos: TIPOS, cadastros: [...CADS, ...extra], centros_custo: CENTROS, ...(comCidade ? { tag_com_cidade: true } : {}) }
    : {})
  const g = {
    ref: Vue.ref,
    computed: Vue.computed,
    definePageMeta: () => {},
    useApi: () => ({ api }),
    useAuthStore: () => ({ user: { role } }),
    useRoute: () => ({ params: { aba } }),
  }
  const nomes = Object.keys(g)
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...nomes, paginaSfc.codigo)(paginaSfc.requerer, mod, mod.exports, ...nomes.map((n) => g[n]))
  const comp = { ...mod.exports.default, render: paginaSfc.render }
  const a = Vue.createSSRApp({ render: () => Vue.h(Vue.Suspense, null, { default: () => Vue.h(comp) }) })
  a.config.warnHandler = () => {}
  a.component('CadastrosTopo', paginaSfc.topo)
  for (const [n, c] of Object.entries(paginaSfc.pecas)) a.component(n, c)
  for (const n of ['RouteTabs', 'CadastrosSubAbas', 'PageHeader', 'Button']) a.component(n, paginaSfc.vazio(n))
  return (await renderToString(a)).replace(/<!--[\s\S]*?-->/g, '')
}

;(async () => {
  // M-148: cada sub-aba mostra só as linhas do tipo dela, em A–Z; nem "Tipo de conta" nem o tipo
  // feito à mão (sem chave) aparecem em nenhuma. M-413: o título é "Cadastros" (o nome da sub-aba
  // não se repete; a fileira diz qual é).
  {
    const esperado = {
      'produtos-categoria': ['acessórios', 'Celular'],
      'produtos-composicao': ['Kit 1', 'Kit 2', 'Kit 10', 'Kit 1'],
      'produtos-condicoes': ['Avulso', 'Salvado'],
      'produtos-cor': [],
      'produtos-modelo': ['M1 Listrada', 'M6 Sorriso', 'ME1 Executivo', 'P1 Brilho Listrada'],
      'tag-envio': ['.rj', '.sp'],
      'categoria-venda': ['Apple', 'Diversos', 'Queima de estoque', 'Regular'],
    }
    const vistos = new Set()
    for (const [rota, , chave] of SUBABAS) {
      const { p } = await pagina({ aba: rota })
      assert.equal(p.subAba.value, rota)
      assert.equal(p.titulo, undefined, 'M-413: sem o título com o nome da sub-aba')
      assert.deepEqual(p.linhasDaAba.value.map((c) => c.nome), esperado[rota], rota)
      assert.ok(p.linhasDaAba.value.every((c) => c.tipo_chave === chave))
      assert.deepEqual(p.cadastrosVisiveis.value, p.linhasDaAba.value, 'sem filtro: todas as linhas da sub-aba')
      assert.equal(p.abaEhVenda.value, chave === 'categoria_venda')
      // M-203: a Produtos categoria também tem a coluna Centro de custo. M-208: a Produtos
      // composição e a Produtos modelo também; a Estrutura, só a Produtos composição.
      const comCentro = ['categoria_venda', 'categoria', 'composicao', 'modelo'].includes(chave)
      assert.equal(p.abaComCentro.value, comCentro)
      assert.equal(p.abaComEstrutura.value, chave === 'composicao')
      assert.equal(p.colunas.value, (comCentro ? 3 : 2) + (chave === 'composicao' ? 1 : 0))
      for (const c of p.linhasDaAba.value) vistos.add(c.id)
    }
    assert.ok(!vistos.has('r-cel'), 'sem "Lojas | Tipo de conta"')
    assert.ok(!vistos.has('m1'), 'o tipo feito à mão fica guardado, sem sub-aba')
    // Categoria de venda: A–Z por centro e, dentro dele, por nome. Só a tela reordena: a lista
    // que veio do servidor (e os ids) fica como veio.
    const { p } = await pagina({ aba: 'categoria-venda' })
    assert.deepEqual(p.linhasDaAba.value.map((c) => [c.centro_custo, c.nome, c.id]), [
      ['Celular', 'Apple', 's1'], ['Celular', 'Diversos', 's4'], ['Mala', 'Queima de estoque', 's2'], ['Mala', 'Regular', 's3'],
    ])
    assert.deepEqual(p.cadastros.value.filter((c) => c.tipo_chave === 'categoria_venda').map((c) => c.id), ['s3', 's2', 's1', 's4'])
    // caminho desconhecido cai em Produtos categoria (a rota só aceita as cinco)
    const { p: q } = await pagina({ aba: 'outra' })
    assert.equal(q.subAba.value, 'produtos-categoria')
  }
  // carrega a tabela; só admin mexe
  {
    const { p } = await pagina()
    assert.equal(p.cadastros.value.length, CADS.length)
    assert.deepEqual(p.centros.value, CENTROS)
    assert.equal(p.isAdmin.value, true)
    const { p: q } = await pagina({ role: 'user' })
    assert.equal(q.isAdmin.value, false)
  }
  // M-105 + M-148: Excel — as linhas da sub-aba na ordem da tela, com as colunas dela (sem Ações)
  // e o texto da tela em cada célula; .csv como o da Tabela de Preços, cadastros-<sub-aba>-<dia>.csv
  {
    const { p: pv } = await pagina({ role: 'user', aba: 'categoria-venda' })
    assert.deepEqual(pv.linhasExcel(), [
      ['Centro de custo', 'Nome'],
      ['Celular', 'Apple'],
      ['Celular', 'Diversos'],
      ['Mala', 'Queima de estoque inativa'],
      ['Mala', 'Regular'],
    ])
    const { p } = await pagina({ role: 'user', aba: 'tag-envio' })
    assert.deepEqual(p.linhasExcel(), [['Nome'], ['.rj'], ['.sp']])
    p.cadastros.value = [cad('c9', 't2', 'Tag de envio', 'tag_envio', 'Cor "azul"')]
    const antes = { document: globalThis.document, criar: URL.createObjectURL, soltar: URL.revokeObjectURL }
    let blob = null
    const link = { clicado: false, click() { this.clicado = true } }
    globalThis.document = { createElement: (tag) => (assert.equal(tag, 'a'), link) }
    URL.createObjectURL = (b) => { blob = b; return 'blob:falso' }
    URL.revokeObjectURL = () => {}
    try {
      p.baixarExcel()
      assert.equal(link.clicado, true)
      assert.equal(link.download, 'cadastros-tag-envio-2026-11-28.csv')
      assert.equal(blob.type, 'text/csv;charset=utf-8')
      const bytes = new Uint8Array(await blob.arrayBuffer())
      assert.deepEqual([...bytes.slice(0, 3)], [0xef, 0xbb, 0xbf], 'BOM para o Excel ler os acentos')
      const texto = new TextDecoder('utf-8', { ignoreBOM: false }).decode(bytes)
      assert.equal(texto, '"Nome"\n"Cor ""azul"""')
      // Sub-aba vazia (ex.: Produtos cor): nada é baixado
      link.clicado = false
      const { p: cor } = await pagina({ aba: 'produtos-cor' })
      cor.baixarExcel()
      assert.equal(link.clicado, false)
    } finally {
      globalThis.document = antes.document
      URL.createObjectURL = antes.criar
      URL.revokeObjectURL = antes.soltar
    }
  }
  // M-148: + Novo cadastro já no tipo da sub-aba; o menu Tipo tem os quatro tipos do Produtos 2
  // (sem Categoria de venda, Tipo de conta nem o feito à mão); repetido mostra a frase do servidor
  {
    for (const [rota, , chave] of SUBABAS.filter(([, , k]) => k !== 'categoria_venda')) {
      const { p } = await pagina({ aba: rota })
      p.abrirCadastro()
      assert.equal(p.cadEhVenda.value, false)
      assert.equal(p.tiposDoMenu.value.find((t) => t.id === p.cadTipo.value).chave, chave, `${rota}: começa no tipo da sub-aba`)
      assert.deepEqual(p.tiposDoMenu.value.map((t) => t.nome), ['Categoria', 'Composição', 'Condição', 'Cor', 'Modelo', 'Tag de envio'])
    }
    const { p, calls } = await pagina({
      aba: 'tag-envio',
      respostas: { 'POST /api/produto-cadastros': erro(409, { code: 'nome_repetido', mensagem: 'Já existe “.sp” em Tag de envio.' }) },
    })
    p.abrirCadastro()
    assert.equal(p.cadTipo.value, 't2')
    p.cadNome.value = '.sp'
    await p.salvarCadastro()
    assert.deepEqual(calls.at(-1), { url: '/api/produto-cadastros', method: 'POST', body: { tipo_id: 't2', nome: '.sp' } })
    assert.equal(p.cadErro.value, 'Já existe “.sp” em Tag de envio.')
    assert.equal(p.cadAberto.value, true, 'a janela fica aberta com o erro')
    // sem nome nada vai ao servidor
    const { p: q, calls: c2 } = await pagina({ aba: 'produtos-cor' })
    q.abrirCadastro()
    assert.equal(q.cadTipo.value, 'tcor')
    await q.salvarCadastro()
    assert.equal(q.cadErro.value, 'Escolha o tipo e digite o nome.')
    assert.ok(!c2.some((c) => c.method === 'POST'))
    q.cadNome.value = 'Azul'
    await q.salvarCadastro()
    assert.deepEqual(c2.find((c) => c.method === 'POST'), { url: '/api/produto-cadastros', method: 'POST', body: { tipo_id: 'tcor', nome: 'Azul' } })
    assert.equal(q.cadAberto.value, false)
  }
  // lápis numa tag em uso: pergunta e reenvia com confirmar
  {
    let vez = 0
    const { p, calls } = await pagina({
      aba: 'tag-envio',
      respostas: {
        'PATCH /api/produto-cadastros/c2': () => (vez++ === 0
          ? Promise.reject(erro(409, { code: 'tag_em_uso', produtos: 639, precisa_confirmar: true, mensagem: '639 produtos terminam com “.sp”.' }))
          : Promise.resolve({})),
      },
    })
    p.abrirCadastro(linhaDe('c2'))
    assert.equal(p.cadTipo.value, 't2', 'o lápis abre no tipo da linha')
    p.cadNome.value = '.sp2'
    await p.salvarCadastro()
    assert.equal(p.cadAviso.value, '639 produtos terminam com “.sp”. Trocar mesmo assim?')
    await p.salvarCadastro(true)
    const patches = calls.filter((c) => c.method === 'PATCH')
    assert.deepEqual(patches.map((c) => c.body.confirmar), [false, true])
    assert.deepEqual(patches[0].body, { tipo_id: 't2', nome: '.sp2', confirmar: false })
    assert.equal(p.cadAberto.value, false)
  }
  // lápis numa categoria em uso: a frase do servidor, nada de confirmar
  {
    const { p } = await pagina({
      respostas: { 'PATCH /api/produto-cadastros/c1': erro(409, { code: 'categoria_em_uso', produtos: 178, mensagem: '178 produtos usam a categoria “Celular”.' }) },
    })
    p.abrirCadastro(linhaDe('c1'))
    p.cadNome.value = 'Celulares'
    await p.salvarCadastro()
    assert.equal(p.cadAviso.value, null)
    assert.equal(p.cadErro.value, '178 produtos usam a categoria “Celular”.')
  }
  // lixeira: pergunta antes, com o uso; categoria em uso não exclui
  {
    const { p, calls } = await pagina({
      respostas: { 'GET /api/produto-cadastros/c1/uso': { regra: 'categoria', produtos: 178, bloqueia: true, mensagem: '178 produtos usam a categoria “Celular”.' } },
    })
    await p.pedirExclusao(linhaDe('c1'))
    assert.equal(p.excluindo.value.id, 'c1')
    assert.equal(p.excluirUso.value.bloqueia, true)
    assert.ok(!calls.some((c) => c.method === 'DELETE'), 'nada é excluído antes da confirmação')
    assert.match(tpl, /v-if="excluirUso && !excluirUso\.bloqueia"[\s\S]{0,200}data-acao="confirmar-exclusao"/, 'sem botão Excluir quando bloqueia')
  }
  {
    const { p, calls } = await pagina({
      aba: 'tag-envio',
      respostas: { 'GET /api/produto-cadastros/c2/uso': { regra: 'tag_envio', produtos: 639, bloqueia: false, mensagem: '639 produtos terminam com “.sp”.' } },
    })
    await p.pedirExclusao(linhaDe('c2'))
    assert.equal(p.excluirUso.value.produtos, 639)
    await p.confirmarExclusao()
    assert.deepEqual(calls.filter((c) => c.method === 'DELETE').map((c) => c.url), ['/api/produto-cadastros/c2?confirmar=true'])
    assert.equal(p.excluindo.value, null)
  }
  // M-107: tipo "Cor" — sub-aba Produtos cor; POST de sempre; cor em uso só avisa (sem Excluir);
  // renomear vai pelo PATCH de sempre
  {
    const verm = cad('k1', 'tcor', 'Cor', 'cor', 'Vermelho')
    const uso = { regra: 'cor', produtos: 2, bloqueia: true, mensagem: '2 produtos usam a cor “Vermelho”. Troque a cor desses produtos antes: nenhum produto pode perder a cor.' }
    const { p, calls } = await pagina({
      aba: 'produtos-cor',
      respostas: {
        'GET /api/produto-cadastros': () => Promise.resolve({ tipos: TIPOS, cadastros: [...CADS, verm], centros_custo: CENTROS }),
        'GET /api/produto-cadastros/k1/uso': uso,
      },
    })
    assert.deepEqual(p.linhasDaAba.value.map((c) => c.id), ['k1'])
    // lixeira da cor em uso: só avisa
    await p.pedirExclusao(verm)
    assert.deepEqual(p.excluirUso.value, uso)
    assert.ok(!calls.some((c) => c.method === 'DELETE'), 'cor em uso não é excluída')
    // lápis: renomear a cor vai sem confirmar, pelo PATCH de sempre
    p.abrirCadastro(verm)
    p.cadNome.value = 'Vermelho Fosco'
    await p.salvarCadastro()
    assert.deepEqual(calls.find((c) => c.method === 'PATCH'), { url: '/api/produto-cadastros/k1', method: 'PATCH', body: { tipo_id: 'tcor', nome: 'Vermelho Fosco', confirmar: false } })
    assert.equal(p.cadErro.value, null)
  }
  // M-122: tipo "Condição" — sub-aba Produtos condições (Avulso, Novo, Salvado em A–Z), POST de
  // sempre; condição em uso só avisa (sem Excluir)
  {
    const conds = ['Salvado', 'Novo', 'Avulso'].map((nome, i) => cad(`q${i}`, 'tcond', 'Condição', 'condicao', nome))
    const uso = { regra: 'condicao', produtos: 1, bloqueia: true, mensagem: '1 produto usa a condição “Avulso”. Desmarque essa condição nesses produtos antes: nenhum produto pode perder a condição.' }
    const { p, calls } = await pagina({
      aba: 'produtos-condicoes',
      respostas: {
        'GET /api/produto-cadastros': () => Promise.resolve({ tipos: TIPOS, cadastros: [linhaDe('c1'), ...conds, linhaDe('c2')], centros_custo: CENTROS }),
        'GET /api/produto-cadastros/q2/uso': uso,
      },
    })
    assert.deepEqual(p.linhasExcel(), [['Nome'], ['Avulso'], ['Novo'], ['Salvado']])
    p.abrirCadastro()
    assert.equal(p.cadTipo.value, 'tcond')
    p.cadNome.value = 'Usado'
    await p.salvarCadastro()
    assert.deepEqual(calls.find((c) => c.method === 'POST'), { url: '/api/produto-cadastros', method: 'POST', body: { tipo_id: 'tcond', nome: 'Usado' } })
    await p.pedirExclusao(conds[2])
    assert.deepEqual(p.excluirUso.value, uso)
    assert.ok(!calls.some((c) => c.method === 'DELETE'), 'condição em uso não é excluída')
  }
  // M-75 + M-148: Novo cadastro na Categoria de venda — o menu Centro de custo (começa vazio) no
  // lugar do Tipo; vai para /categorias-venda; o limite mostra a frase do servidor como veio
  {
    const limite = 'Este centro de custo já tem 10 categorias de venda.'
    const { p, calls } = await pagina({
      aba: 'categoria-venda',
      respostas: { 'POST /api/produto-cadastros/categorias-venda': erro(409, { code: 'categoria_venda_limite', mensagem: limite }) },
    })
    p.abrirCadastro()
    assert.equal(p.cadEhVenda.value, true)
    assert.equal(p.cadCentro.value, '', 'nenhum centro escolhido de início')
    p.cadNome.value = 'Mochilas'
    await p.salvarCadastro()
    assert.equal(p.cadErro.value, 'Escolha o centro de custo.')
    assert.ok(!calls.some((c) => c.method === 'POST'), 'sem centro nada vai ao servidor')
    p.cadCentro.value = 'r-mala'
    p.cadNome.value = ''
    await p.salvarCadastro()
    assert.equal(p.cadErro.value, 'Digite o nome.')
    p.cadNome.value = 'Mochilas'
    await p.salvarCadastro()
    assert.deepEqual(calls.at(-1), {
      url: '/api/produto-cadastros/categorias-venda',
      method: 'POST',
      body: { centro_custo_id: 'r-mala', nome: 'Mochilas' },
    })
    assert.equal(p.cadErro.value, limite)
    assert.equal(p.cadAberto.value, true)
  }
  // M-148: o menu Centro de custo — os centros que recebem categoria de venda, pelo nome, em A–Z;
  // o centro novo (Brinquedos, sem raiz) não tem tabela na aba Contas e não aparece
  {
    const { p } = await pagina({ aba: 'categoria-venda' })
    assert.deepEqual(p.centrosDoMenu.value.map((t) => [t.id, t.nome]), [['r-cel', 'Celular'], ['r-mala', 'Mala']])
  }
  // M-75: lápis numa Categoria de venda — só o nome, pela rota dela; o centro só aparece;
  // a recusa do nome fixo aparece como veio
  {
    const fixo = '“Apple” não pode trocar de nome: outras partes do sistema procuram esta categoria pelo nome “Apple”.'
    const { p, calls } = await pagina({
      aba: 'categoria-venda',
      respostas: { 'PATCH /api/produto-cadastros/categorias-venda/s1': erro(409, { code: 'categoria_venda_nome_fixo', mensagem: fixo }) },
    })
    p.abrirCadastro(linhaDe('s1'))
    assert.equal(p.cadEhVenda.value, true)
    assert.equal(p.cadCentro.value, '', 'no lápis o centro não é escolhido (só aparece)')
    p.cadNome.value = 'iPhone'
    await p.salvarCadastro()
    assert.deepEqual(calls.at(-1), { url: '/api/produto-cadastros/categorias-venda/s1', method: 'PATCH', body: { nome: 'iPhone' } })
    assert.equal(p.cadErro.value, fixo)
  }
  // M-75: no lápis de uma Categoria comum, o menu de tipo não oferece Categoria de venda
  {
    const { p } = await pagina()
    p.abrirCadastro(linhaDe('c1'))
    assert.equal(p.cadEhVenda.value, false)
    assert.deepEqual(p.tiposDoMenu.value.map((t) => t.id), ['t1', 'tcomp', 'tcond', 'tcor', 'tmod', 't2'])
    assert.equal(p.cadTipo.value, 't1')
  }
  // M-203: no lápis de uma Condição, Cor ou Tag de envio, o Tipo não oferece Categoria (o lápis
  // não escolhe centro e o servidor recusa; M-208: nem Composição e Modelo); no Novo cadastro e no
  // lápis da Categoria, todos
  {
    const azul = cad('z1', 'tcor', 'Cor', 'cor', 'Azul')
    const { p } = await pagina({
      respostas: {
        'GET /api/produto-cadastros': () => Promise.resolve({ tipos: TIPOS, cadastros: [...CADS, azul], centros_custo: CENTROS }),
      },
    })
    for (const linha of [linhaDe('q1'), azul, linhaDe('c2')]) {
      p.abrirCadastro(linha)
      assert.equal(p.cadEditando.value.id, linha.id)
      assert.equal(p.cadEhCategoria.value, false, linha.nome)
      assert.deepEqual(p.tiposDaJanela.value.map((t) => t.id), ['tcond', 'tcor', 't2'], `${linha.nome}: sem Categoria`)
      assert.equal(p.cadTipo.value, linha.tipo_id, `${linha.nome}: o tipo da linha segue marcado`)
    }
    p.abrirCadastro(linhaDe('c1'))
    assert.deepEqual(p.tiposDaJanela.value.map((t) => t.id), ['t1', 'tcomp', 'tcond', 'tcor', 'tmod', 't2'], 'lápis da Categoria (Tipo travado)')
    p.abrirCadastro()
    assert.deepEqual(p.tiposDaJanela.value.map((t) => t.id), ['t1', 'tcomp', 'tcond', 'tcor', 'tmod', 't2'], 'Novo cadastro: os seis')
  }
  // M-579: a Categoria de venda sem a lixeira de um item (M-75/M-90/M-91): a seleção e o lote da
  // peça da M-550. As regras da exclusão de hoje ficam no servidor (a rota de lote chama a mesma
  // exclusão; tests/test_categorias_venda_lote_m579.py); a janela e os cliques de verdade em
  // tests/cadastro-categoria-venda-lote-m579.cjs.
  {
    const ROTA = '/api/produto-cadastros/categorias-venda/excluir-varios'
    const posts = (calls) => calls.filter((c) => c.method === 'POST' && c.url === ROTA)
    const leituras = (calls) => calls.filter((c) => c.url === '/api/produto-cadastros').length
    const DETALHES = {
      s1: { texto: 'sem uso', centro_custo: 'Celular', centro_id: 'r-cel', em_uso: false, produtos: 0, contas: 0, avisos: [], sobem: ['Diversos'], contas_centro: 40, destinos: [] },
      s4: {
        texto: '11 produtos', centro_custo: 'Celular', centro_id: 'r-cel', em_uso: true, produtos: 11, contas: 0,
        mensagem: '“Diversos” (Celular) está em uso: 11 produtos da Tabela de Preços.', avisos: [], sobem: [], contas_centro: 40,
        destinos: [{ id: 's1', nome: 'Apple' }, { id: 'd3', nome: 'Regular' }],
      },
    }
    const respostaLote = (opts) => Promise.resolve(
      opts.body.so_conferir
        ? { detalhes: Object.fromEntries(opts.body.ids.map((id) => [id, DETALHES[id]])), recusados: [] }
        : { excluidos: ['s1'], recusados: [{ id: 's4', nome: 'Celular › Diversos', motivo: 'em uso: 11 produtos' }], notas: [] },
    )
    // (a) o contador da peça com as linhas da tela; nas outras sub-abas, a peça fica sem linhas.
    {
      const { p } = await pagina({ aba: 'categoria-venda' })
      const s = p.selecaoVenda
      assert.equal(s.contador, '4 categorias · 0 selecionadas')
      assert.equal(s.podeMarcar, true)
      assert.equal(s.excluir.dica, 'Só administrador')
      assert.deepEqual(s.extras, [], 'sem botões extras')
      s.alternarTodos()
      assert.equal(s.contador, '4 categorias · 4 selecionadas', 'Selecionar todos: as linhas da tela')
      s.limpar()
      assert.equal(s.contador, '4 categorias · 0 selecionadas', 'o × limpa')
      for (const [rota, , chave] of SUBABAS) {
        if (chave === 'categoria_venda') continue
        const { p: o } = await pagina({ aba: rota })
        assert.equal(o.selecaoVenda.itens.length, 0, `${rota}: a peça não pega linha de outra sub-aba`)
        // M-551 + M-579: nas outras sub-abas, a peça delas (M-551), não a da Categoria de venda.
        assert.ok(o.selecao.value && o.selecaoDaAba.value === o.selecao.value, `${rota}: a peça da sub-aba (M-551)`)
        assert.notEqual(o.selecaoDaAba.value, o.selecaoVenda, rota)
      }
      assert.equal(p.selecao.value, null, 'Categoria de venda: nenhuma das seis peças da M-551')
      assert.equal(p.selecaoDaAba.value, p.selecaoVenda, 'Categoria de venda: a peça dela (M-579)')
      for (const [chave, sel] of Object.entries(p.selecoes)) {
        assert.equal(sel.itens.length, 0, `${chave}: a peça da M-551 não pega a Categoria de venda`)
      }
    }
    // (b)+(c)+(d) duas marcadas: a janela pede o "só conferir" (o destino zerado: "Não
    // transferir"); com o destino escolhido, o lote vai com os ids, o que a janela mostrou e o
    // destino; a recusada segue marcada, a que saiu sai da seleção e a tabela é relida.
    {
      const { p, calls } = await pagina({ aba: 'categoria-venda', respostas: { [`POST ${ROTA}`]: respostaLote } })
      const s = p.selecaoVenda
      const linha = (id) => p.cadastrosVisiveis.value.find((c) => c.id === id)
      s.alternar(linha('s1'))
      s.alternar(linha('s4'))
      assert.equal(s.contador, '4 categorias · 2 selecionadas')
      p.destinoLote.value = 'velho'
      await s.abrir(s.excluir)
      assert.equal(p.destinoLote.value, '', 'cada janela começa em "Não transferir"')
      assert.deepEqual(posts(calls).map((c) => c.body), [{ destino_id: null, ids: ['s1', 's4'], so_conferir: true }])
      assert.equal(s.titulo, 'Excluir selecionadas')
      assert.equal(s.detalheTexto(linha('s4')), '11 produtos')
      assert.equal(s.nomeDe(linha('s4')), 'Celular › Diversos')
      assert.equal(s.podeConfirmar, true, 'o Excluir liga quando o detalhe chega')
      p.destinoLote.value = 'd3'
      const antes = leituras(calls)
      await s.confirmar()
      assert.deepEqual(posts(calls).at(-1).body, {
        destino_id: 'd3', ids: ['s1', 's4'], confirmados: ['s1', 's4'], vistos: { s1: 'sem uso', s4: '11 produtos' },
      })
      assert.equal(posts(calls).length, 2, 'um pedido só para o lote')
      assert.ok(!calls.some((c) => c.method === 'DELETE'), 'nada pela rota de um item')
      assert.deepEqual(s.selecionados.map((c) => c.id), ['s4'], 'a recusada segue marcada')
      assert.equal(s.resultado.feitos.length, 1)
      assert.deepEqual(s.resultado.recusados, [{ id: 's4', nome: 'Celular › Diversos', motivo: 'em uso: 11 produtos' }])
      assert.equal(s.textoResultado, '1 excluída; 1 recusada:')
      assert.equal(leituras(calls), antes + 1, 'relê a tabela depois')
    }
    // Layout e Atualizar limpam a seleção (a sub-aba também: limparAo).
    {
      const { p, calls } = await pagina({ aba: 'categoria-venda' })
      const s = p.selecaoVenda
      s.alternarTodos()
      p.marcarFiltro('nome', false)
      await Vue.nextTick()
      assert.equal(s.selecionados.length, 0, 'o Layout limpa')
      p.marcarFiltro('nome', true)
      s.alternarTodos()
      assert.equal(s.selecionados.length, 4)
      const antes = leituras(calls)
      await p.atualizar()
      assert.equal(s.selecionados.length, 0, 'o Atualizar limpa')
      assert.equal(leituras(calls), antes + 1, 'e relê')
    }
    // (f) clicar na linha abre a janela do lápis (administrador); (h) quem não é administrador:
    // caixinhas, Selecionar todos e lixeira desligados com "Só administrador"; a linha não abre.
    {
      const { p } = await pagina({ aba: 'categoria-venda' })
      assert.equal(p.linhaAbre.value, true)
      p.abrirLinha(linhaDe('s4'))
      assert.equal(p.cadAberto.value, true)
      assert.equal(p.cadEditando.value.id, 's4')
      assert.equal(p.cadEhVenda.value, true)
      const { p: q, calls } = await pagina({ aba: 'categoria-venda', role: 'user' })
      const s = q.selecaoVenda
      assert.equal(q.linhaAbre.value, false)
      q.abrirLinha(linhaDe('s4'))
      assert.equal(q.cadAberto.value, false)
      assert.equal(s.podeMarcar, false)
      assert.equal(s.dicaMarcar, 'Só administrador')
      s.alternarTodos()
      s.alternar(linhaDe('s4'))
      assert.equal(s.contador, '4 categorias · 0 selecionadas')
      await s.abrir(s.excluir)
      assert.equal(s.janelaAcao, null)
      assert.ok(!calls.some((c) => c.method === 'POST'))
    }
    // Limite da peça: mais de 1.000 de uma vez recusa tudo sem chamar o servidor.
    {
      const muitas = Array.from({ length: 1001 }, (_, i) => venda(`x${i}`, `Teste ${i}`, 'Celular'))
      const { p, calls } = await pagina({
        aba: 'categoria-venda',
        respostas: { 'GET /api/produto-cadastros': { tipos: TIPOS, cadastros: muitas, centros_custo: CENTROS } },
      })
      const s = p.selecaoVenda
      s.alternarTodos()
      assert.equal(s.contador, '1.001 categorias · 1.001 selecionadas')
      await s.abrir(s.excluir)
      assert.equal(s.acimaDoLimite, true)
      assert.equal(s.podeConfirmar, false)
      assert.ok(!calls.some((c) => c.method === 'POST'), 'nem o "só conferir" vai')
    }
  }
  // M-106 + M-148: Layout ▾ — um filtro por coluna da sub-aba (múltipla escolha): Nome; na
  // Categoria de venda, Centro de custo e Nome
  {
    const { p } = await pagina()
    const ids = () => p.cadastrosVisiveis.value.map((c) => c.id)
    // M-203: na Produtos categoria, Centro de custo e Nome (as duas sem centro: "—").
    assert.deepEqual(p.FILTROS_LAYOUT.value.map((f) => f.titulo), ['Centro de custo', 'Nome'])
    assert.deepEqual(p.opcoesFiltro.value.centro, ['—'])
    assert.deepEqual(p.opcoesFiltro.value.nome, ['acessórios', 'Celular'], 'só os nomes da sub-aba, em A–Z')
    assert.equal(p.filtroLigado.value, false)
    assert.deepEqual(ids(), ['c3', 'c1'])
    p.marcarFiltro('nome', false)
    assert.deepEqual(ids(), [])
    assert.equal(p.filtroLigado.value, true, 'filtro ligado: borda azul')
    p.alternarFiltro('nome', 'Celular', true)
    assert.deepEqual(ids(), ['c1'])
    // o Atualizar relê a tabela e mantém o que está marcado
    await p.load()
    assert.deepEqual(ids(), ['c1'])
    p.marcarFiltro('nome', true)
    assert.deepEqual(ids(), ['c3', 'c1'])
    assert.equal(p.filtroLigado.value, false)
  }
  {
    const { p } = await pagina({ aba: 'categoria-venda' })
    const ids = () => p.cadastrosVisiveis.value.map((c) => c.id)
    assert.deepEqual(p.FILTROS_LAYOUT.value.map((f) => f.titulo), ['Centro de custo', 'Nome'])
    assert.deepEqual(p.opcoesFiltro.value.centro, ['Celular', 'Mala'])
    assert.deepEqual(p.opcoesFiltro.value.nome, ['Apple', 'Diversos', 'Queima de estoque', 'Regular'])
    assert.deepEqual(ids(), ['s1', 's4', 's2', 's3'])
    p.marcarFiltro('centro', false)
    p.alternarFiltro('centro', 'Mala', true)
    assert.deepEqual(ids(), ['s2', 's3'])
    p.alternarFiltro('nome', 'Queima de estoque', false)
    assert.deepEqual(ids(), ['s3'], 'Centro de custo e Nome marcados ao mesmo tempo')
    assert.equal(p.opcoesFiltro.value.nome.length, 4, 'as opções de um filtro não mudam com os outros')
    for (const f of p.FILTROS_LAYOUT.value) p.marcarFiltro(f.campo, true)
    assert.deepEqual(ids(), ['s1', 's4', 's2', 's3'])
  }
  // M-203: Produtos categoria — Centro de custo | Nome, por centro e nome ("—" sem centro), também
  // no Excel e no Layout; o Novo cadastro do tipo Categoria pede o centro (TODOS os centros, A–Z,
  // até o sem tabela) e manda no POST; outro tipo não pede; o lápis só manda o nome (Tipo travado)
  {
    const cats = [
      cad('k1', 't1', 'Categoria', 'categoria', 'Mala Kit', { centro_custo: 'Mala', centro_custo_id: 'r-mala' }),
      cad('k2', 't1', 'Categoria', 'categoria', 'Celular', { centro_custo: 'Celular', centro_custo_id: 'r-cel' }),
      cad('k3', 't1', 'Categoria', 'categoria', 'Acessórios', { centro_custo: 'Celular', centro_custo_id: 'r-cel' }),
      cad('k4', 't1', 'Categoria', 'categoria', 'Insumos', { centro_custo: 'Insumos', centro_custo_id: 'cc-ins' }),
      cad('k5', 't1', 'Categoria', 'categoria', 'Sem centro'),
    ]
    const { p, calls } = await pagina({
      respostas: {
        'GET /api/produto-cadastros': () => Promise.resolve({
          tipos: TIPOS,
          cadastros: [...CADS.filter((c) => c.tipo_chave !== 'categoria'), ...cats],
          centros_custo: CENTROS,
        }),
      },
    })
    assert.equal(p.abaComCentro.value, true)
    assert.equal(p.colunas.value, 3)
    assert.deepEqual(p.linhasDaAba.value.map((c) => [c.centro_custo ?? null, c.nome]), [
      [null, 'Sem centro'],
      ['Celular', 'Acessórios'],
      ['Celular', 'Celular'],
      ['Insumos', 'Insumos'],
      ['Mala', 'Mala Kit'],
    ])
    assert.deepEqual(p.linhasExcel(), [
      ['Centro de custo', 'Nome'],
      ['—', 'Sem centro'],
      ['Celular', 'Acessórios'],
      ['Celular', 'Celular'],
      ['Insumos', 'Insumos'],
      ['Mala', 'Mala Kit'],
    ])
    assert.deepEqual(p.FILTROS_LAYOUT.value.map((f) => f.titulo), ['Centro de custo', 'Nome'])
    assert.ok(p.opcoesFiltro.value.centro.includes('—'))
    assert.deepEqual(p.opcoesFiltro.value.centro.filter((v) => v !== '—'), ['Celular', 'Insumos', 'Mala'])
    p.marcarFiltro('centro', false)
    p.alternarFiltro('centro', 'Celular', true)
    assert.deepEqual(p.cadastrosVisiveis.value.map((c) => c.id), ['k3', 'k2'])
    p.marcarFiltro('centro', true)

    // Novo cadastro: já no tipo Categoria, com o menu Centro de custo (começa vazio)
    p.abrirCadastro()
    assert.equal(p.cadTipo.value, 't1')
    assert.equal(p.cadEhCategoria.value, true)
    assert.equal(p.cadCentro.value, '')
    assert.deepEqual(
      p.centrosDaCategoria.value.map((c) => c.nome),
      ['Brinquedos', 'Celular', 'Mala'],
      'todos os centros em A–Z, sem o filtro da Tabela de Preços',
    )
    p.cadNome.value = 'Bolsas'
    await p.salvarCadastro()
    assert.equal(p.cadErro.value, 'Escolha o centro de custo.')
    assert.ok(!calls.some((c) => c.method === 'POST'), 'sem centro nada vai ao servidor')
    p.cadCentro.value = 'cc-brinq'
    await p.salvarCadastro()
    assert.deepEqual(calls.find((c) => c.method === 'POST'), {
      url: '/api/produto-cadastros',
      method: 'POST',
      body: { tipo_id: 't1', nome: 'Bolsas', centro_custo_id: 'cc-brinq' },
    })
    assert.equal(p.cadAberto.value, false)
    // Trocando o Tipo para Cor, o centro some e não é pedido
    p.abrirCadastro()
    p.cadTipo.value = 'tcor'
    assert.equal(p.cadEhCategoria.value, false)
    p.cadNome.value = 'Azul'
    await p.salvarCadastro()
    assert.deepEqual(calls.filter((c) => c.method === 'POST').at(-1).body, { tipo_id: 'tcor', nome: 'Azul' })
    // Lápis: o centro só aparece; só o nome muda (o Tipo vai o mesmo)
    p.abrirCadastro(cats[2])
    assert.equal(p.cadEhCategoria.value, true)
    p.cadNome.value = 'Acessórios Celular'
    await p.salvarCadastro()
    assert.deepEqual(calls.find((c) => c.method === 'PATCH'), {
      url: '/api/produto-cadastros/k3',
      method: 'PATCH',
      body: { tipo_id: 't1', nome: 'Acessórios Celular', confirmar: false },
    })
    // Na Categoria de venda o menu continua o de antes (centrosDoMenu) e a janela não é de Categoria
    const { p: pv } = await pagina({ aba: 'categoria-venda' })
    pv.abrirCadastro()
    assert.equal(pv.cadEhCategoria.value, false)
  }
  // M-208: Produtos composição — Centro de custo | Nome | Estrutura, por centro e nome com o número
  // na ordem (Kit 2 antes de Kit 10), "—" sem estrutura; Layout e Excel com as mesmas colunas
  {
    const { p } = await pagina({ role: 'user', aba: 'produtos-composicao' })
    assert.equal(p.subAba.value, 'produtos-composicao')
    assert.deepEqual(p.linhasDaAba.value.map((c) => [c.centro_custo, c.nome, c.estrutura]), [
      ['Celular', 'Kit 1', '+a001'],
      ['Celular', 'Kit 2', '+a003'],
      ['Celular', 'Kit 10', '+a003+a019+a020'],
      ['Mala', 'Kit 1', null],
    ])
    assert.deepEqual(p.linhasExcel(), [
      ['Centro de custo', 'Nome', 'Estrutura'],
      ['Celular', 'Kit 1', '+a001'],
      ['Celular', 'Kit 2', '+a003'],
      ['Celular', 'Kit 10', '+a003+a019+a020'],
      ['Mala', 'Kit 1', '—'],
    ])
    assert.deepEqual(p.FILTROS_LAYOUT.value.map((f) => f.titulo), ['Centro de custo', 'Nome', 'Estrutura'])
    assert.deepEqual(p.opcoesFiltro.value.centro, ['Celular', 'Mala'])
    assert.deepEqual(p.opcoesFiltro.value.nome, ['Kit 1', 'Kit 2', 'Kit 10'], 'o número na ordem, sem repetir')
    assert.deepEqual(p.opcoesFiltro.value.estrutura, ['—', '+a001', '+a003', '+a003+a019+a020'])
    p.marcarFiltro('estrutura', false)
    p.alternarFiltro('estrutura', '+a003', true)
    assert.deepEqual(p.cadastrosVisiveis.value.map((c) => c.id), ['p2'])
    assert.equal(p.filtroLigado.value, true)
    p.marcarFiltro('estrutura', true)
    p.alternarFiltro('nome', 'Kit 1', false)
    assert.deepEqual(p.cadastrosVisiveis.value.map((c) => c.id), ['p2', 'p3'], 'Kit 1 sai dos dois centros')
  }
  // M-208: Produtos modelo — Centro de custo | Nome (M1 … M6, ME1, P1), sem Estrutura
  {
    const { p } = await pagina({ role: 'user', aba: 'produtos-modelo' })
    assert.equal(p.subAba.value, 'produtos-modelo')
    assert.equal(p.colunas.value, 3)
    assert.deepEqual(p.linhasExcel(), [
      ['Centro de custo', 'Nome'],
      ['Mala', 'M1 Listrada'],
      ['Mala', 'M6 Sorriso'],
      ['Mala', 'ME1 Executivo'],
      ['Mala', 'P1 Brilho Listrada'],
    ])
    assert.deepEqual(p.FILTROS_LAYOUT.value.map((f) => f.titulo), ['Centro de custo', 'Nome'])
    assert.deepEqual(p.opcoesFiltro.value.nome, ['M1 Listrada', 'M6 Sorriso', 'ME1 Executivo', 'P1 Brilho Listrada'])
    // As sub-abas de antes seguem só A–Z (sem o número na ordem): nada muda nelas.
    const { p: tag } = await pagina({
      aba: 'tag-envio',
      respostas: {
        'GET /api/produto-cadastros': () => Promise.resolve({
          tipos: TIPOS,
          cadastros: ['.a10', '.a2'].map((n, i) => cad(`t${i}`, 't2', 'Tag de envio', 'tag_envio', n)),
          centros_custo: CENTROS,
        }),
      },
    })
    assert.deepEqual(tag.linhasDaAba.value.map((c) => c.nome), ['.a10', '.a2'])
  }
  // M-208: Novo cadastro na Produtos composição — já no tipo Composição; Centro de custo (todos,
  // A–Z; começa vazio), Nome ("ex.: Kit 1") e Estrutura; o POST de sempre com o centro e a
  // estrutura; nome repetido no centro mostra a frase do servidor
  {
    const repetido = 'Já existe “Kit 1” em Composição.'
    let vez = 0
    const { p, calls } = await pagina({
      aba: 'produtos-composicao',
      respostas: {
        'POST /api/produto-cadastros': () => (vez++ === 0
          ? Promise.reject(erro(409, { code: 'nome_repetido', mensagem: repetido }))
          : Promise.resolve({})),
      },
    })
    p.abrirCadastro()
    assert.equal(p.cadTipo.value, 'tcomp')
    assert.equal(p.cadTemCentro.value, true)
    assert.equal(p.cadEhComposicao.value, true)
    assert.equal(p.cadEhCategoria.value, false)
    assert.equal(p.exemploNome.value, 'ex.: Kit 1')
    assert.equal(p.cadCentro.value, '')
    assert.equal(p.cadEstrutura.value, '')
    assert.deepEqual(p.centrosDaCategoria.value.map((c) => c.nome), ['Brinquedos', 'Celular', 'Mala'])
    p.cadNome.value = 'Kit 1'
    p.cadEstrutura.value = '+a001'
    await p.salvarCadastro()
    assert.equal(p.cadErro.value, 'Escolha o centro de custo.')
    assert.ok(!calls.some((c) => c.method === 'POST'), 'sem centro nada vai ao servidor')
    p.cadCentro.value = 'r-cel'
    await p.salvarCadastro()
    assert.deepEqual(calls.filter((c) => c.method === 'POST').at(-1), {
      url: '/api/produto-cadastros',
      method: 'POST',
      body: { tipo_id: 'tcomp', nome: 'Kit 1', centro_custo_id: 'r-cel', estrutura: '+a001' },
    })
    assert.equal(p.cadErro.value, repetido)
    assert.equal(p.cadAberto.value, true, 'a janela fica aberta com o erro')
    p.cadNome.value = 'Kit 9'
    p.cadEstrutura.value = '+a001+a019'
    await p.salvarCadastro()
    assert.deepEqual(calls.filter((c) => c.method === 'POST').at(-1).body, {
      tipo_id: 'tcomp', nome: 'Kit 9', centro_custo_id: 'r-cel', estrutura: '+a001+a019',
    })
    assert.equal(p.cadAberto.value, false)
    // Trocando o Tipo para Cor: sem centro e sem estrutura
    p.abrirCadastro()
    p.cadCentro.value = 'r-cel'
    p.cadEstrutura.value = '+a001'
    p.cadTipo.value = 'tcor'
    assert.equal(p.cadTemCentro.value, false)
    assert.equal(p.cadEhComposicao.value, false)
    assert.equal(p.exemploNome.value, 'ex.: .sp ou Celular')
    p.cadNome.value = 'Azul'
    await p.salvarCadastro()
    assert.deepEqual(calls.filter((c) => c.method === 'POST').at(-1).body, { tipo_id: 'tcor', nome: 'Azul' })
  }
  // M-208: Novo cadastro na Produtos modelo — já no tipo Modelo, com o centro e "ex.: M1 Listrada";
  // sem Estrutura no POST
  {
    const { p, calls } = await pagina({ aba: 'produtos-modelo' })
    p.abrirCadastro()
    assert.equal(p.cadTipo.value, 'tmod')
    assert.equal(p.cadTemCentro.value, true)
    assert.equal(p.cadEhComposicao.value, false)
    assert.equal(p.exemploNome.value, 'ex.: M1 Listrada')
    p.cadCentro.value = 'r-mala'
    await p.salvarCadastro()
    assert.equal(p.cadErro.value, 'Escolha o tipo e digite o nome.', 'sem nome nada vai')
    assert.ok(!calls.some((c) => c.method === 'POST'))
    p.cadNome.value = 'P9 Nova'
    p.cadEstrutura.value = '+a001' // sobra de outra janela: o Modelo não manda
    await p.salvarCadastro()
    assert.deepEqual(calls.find((c) => c.method === 'POST'), {
      url: '/api/produto-cadastros',
      method: 'POST',
      body: { tipo_id: 'tmod', nome: 'P9 Nova', centro_custo_id: 'r-mala' },
    })
  }
  // M-208: lápis — Tipo e centro travados; na Composição o nome e a estrutura vão no PATCH de
  // sempre (vazia apaga); no Modelo, só o nome
  {
    const { p, calls } = await pagina({ aba: 'produtos-composicao' })
    const kit2 = linhaDe('p2')
    p.abrirCadastro(kit2)
    assert.equal(p.cadTipo.value, 'tcomp')
    assert.equal(p.cadTemCentro.value, true, 'Tipo travado e o centro só aparece')
    assert.equal(p.cadEstrutura.value, '+a003', 'a estrutura da linha')
    assert.deepEqual(p.tiposDaJanela.value.map((t) => t.id), ['t1', 'tcomp', 'tcond', 'tcor', 'tmod', 't2'])
    p.cadNome.value = 'Kit 2A'
    p.cadEstrutura.value = ''
    await p.salvarCadastro()
    assert.deepEqual(calls.find((c) => c.method === 'PATCH'), {
      url: '/api/produto-cadastros/p2',
      method: 'PATCH',
      body: { tipo_id: 'tcomp', nome: 'Kit 2A', confirmar: false, estrutura: '' },
    })
    p.abrirCadastro(linhaDe('p9'))
    assert.equal(p.cadEstrutura.value, '', 'sem estrutura: campo vazio')
    p.abrirCadastro(linhaDe('o1'))
    assert.equal(p.cadTemCentro.value, true)
    assert.equal(p.cadEhComposicao.value, false)
    p.cadNome.value = 'M1 Listrada Nova'
    await p.salvarCadastro()
    assert.deepEqual(calls.filter((c) => c.method === 'PATCH').at(-1).body, { tipo_id: 'tmod', nome: 'M1 Listrada Nova', confirmar: false })
  }
  // M-208: lixeira — composição ou modelo em uso só avisa (sem Excluir); sem uso, DELETE de sempre
  {
    const uso = { regra: 'composicao', produtos: 3, bloqueia: true, mensagem: '3 produtos usam a composição “Kit 1”. Troque a composição desses produtos antes: nenhum produto pode perder a composição.' }
    const { p, calls } = await pagina({
      aba: 'produtos-composicao',
      respostas: {
        'GET /api/produto-cadastros/p1/uso': uso,
        'GET /api/produto-cadastros/o4/uso': { regra: 'modelo', produtos: 0, bloqueia: false, mensagem: null },
      },
    })
    await p.pedirExclusao(linhaDe('p1'))
    assert.deepEqual(p.excluirUso.value, uso)
    assert.ok(!calls.some((c) => c.method === 'DELETE'), 'em uso não é excluída')
    await p.pedirExclusao(linhaDe('o4'))
    await p.confirmarExclusao()
    assert.deepEqual(calls.filter((c) => c.method === 'DELETE').map((c) => c.url), ['/api/produto-cadastros/o4?confirmar=true'])
  }
  // M-209: o HTML de verdade (o setup e o template desta página num app SSR, com o api falso):
  // Produtos modelo "Mala | M1 Listrada | lápis e lixeira" com "Mala" à esquerda e "M1 Listrada"
  // no centro; Produtos composição "Celular | Kit 1 | +a001 | …" com "Kit 1" e "+a001" no centro;
  // tabela sem centro (Produtos cor) com o Nome à esquerda e as Ações no centro. Nenhuma célula
  // com borda (só o traço de cima da linha).
  {
    const classes = (tag) => (/\bclass="([^"]*)"/.exec(tag)?.[1] ?? '').split(/\s+/).filter(Boolean)
    const tabela = (h) => h.slice(h.indexOf('<table'), h.indexOf('</table>'))
    const ths = (h) => [...tabela(h).matchAll(/<th\b([^>]*)>([^<]*)<\/th>/g)].map((m) => ({ cls: classes(m[0]), texto: m[2].trim() }))
    const linhaHtml = (h, nome) => {
      const i = h.indexOf(`data-cadastro="${nome}"`)
      assert.ok(i > 0, `linha ${nome}`)
      const tr = h.slice(h.lastIndexOf('<tr', i), h.indexOf('</tr>', i))
      return {
        tr: classes(tr.slice(0, tr.indexOf('>') + 1)),
        tds: [...tr.matchAll(/<td\b[^>]*>([\s\S]*?)<\/td>/g)].map((m) => ({
          cls: classes(m[0].slice(0, m[0].indexOf('>') + 1)),
          texto: m[1].replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim(),
          html: m[1],
        })),
      }
    }
    // M-241 (02/12/2026): o alinhamento vem da .tabela-padrao (1ª coluna à esquerda, o resto no
    // centro); a célula não traz text-left/text-center próprios. A 1ª coluna tem recuo de 8px.
    const semAlinhar = (cls) => !cls.some((c) => /^text-(left|center|right)$/.test(c))
    const esquerda = (cls) => cls.includes('px-2') && !cls.includes('px-1') && semAlinhar(cls)
    const centro = (cls) => cls.includes('px-1') && !cls.includes('px-2') && semAlinhar(cls)
    // M-551: com a caixinha na frente, a 1ª coluna de dados traz o text-left (recuo de 8px).
    const esquerdaDados = (cls) => cls.includes('px-2') && !cls.includes('px-1') && cls.includes('text-left') && !cls.includes('text-center')
    const caixinha = (html) => /<input\b[^>]*>/.exec(html)?.[0] ?? null
    const semBorda = (h) => {
      for (const m of tabela(h).matchAll(/<t[hd]\b[^>]*>/g)) {
        assert.ok(!classes(m[0]).some((c) => c.startsWith('border')), `sem linha vertical: ${m[0]}`)
      }
    }
    const cab = (h) => {
      const t = tabela(h)
      assert.match(h, /<table class="tabela-padrao w-full text-sm border-collapse">/)
      assert.match(t, /<thead class="sticky top-0 z-10">/)
      for (const th of ths(h)) {
        for (const c of ['h-6', 'py-0', 'align-middle', 'whitespace-nowrap']) {
          assert.ok(th.cls.includes(c), `${th.texto}: ${c}`)
        }
        for (const c of ['text-[11px]', 'font-semibold', 'bg-background']) {
          assert.ok(!th.cls.includes(c), `${th.texto}: sem ${c} (vem da .tabela-padrao)`)
        }
      }
    }

    // M-413: o topo de verdade nas sete sub-abas — "Cadastros" uma vez, primeiro na página, sem o
    // nome da sub-aba como título; a 1ª fileira e a 2ª dentro do topo, nesta ordem; a barra Layout |
    // Excel | Atualizar | + Novo cadastro antes da moldura; o + Novo cadastro só do administrador.
    for (const [aba, nome] of SUBABAS) {
      for (const role of ['admin', 'user']) {
        const h = await paginaHtml({ aba, role })
        assert.equal((h.match(/<h1\b/g) || []).length, 1, `${aba}: um título só`)
        assert.match(h, /<h1 class="cadastros-topo-titulo text-xl sm:text-\[22px\] font-semibold tracking-tight leading-tight"[^>]*>Cadastros<\/h1>/, `${aba}: "Cadastros"`)
        assert.ok(h.indexOf('>Cadastros</h1>') < h.indexOf('data-stub="RouteTabs"'), 'título primeiro')
        assert.ok(h.indexOf('data-stub="RouteTabs"') < h.indexOf('data-stub="CadastrosSubAbas"'), '1ª e 2ª fileiras')
        assert.ok(!h.includes(`>${nome}</h1>`), `${aba}: o nome da sub-aba não se repete`)
        assert.doesNotMatch(h, /page-header/, 'sem o PageHeader')
        const barra = h.slice(h.indexOf('data-cadastros-barra'), h.indexOf('<table'))
        const ordem = ['data-acao="layout"', 'data-acao="excel"', 'data-acao="atualizar"'].map((t) => barra.indexOf(t))
        assert.ok(ordem.every((i, k) => i > 0 && (k === 0 || i > ordem[k - 1])), `${aba}: Layout | Excel | Atualizar`)
        // M-551: nas seis sub-abas de produtos, + Incluir (desligado com a dica para quem não é
        // administrador) e, à direita, a peça (Selecionar todos | lixeira | contador). M-579: na
        // Categoria de venda também, com a peça dela. Juntas: nas sete, uma peça por sub-aba, e o +
        // Novo cadastro saiu de todas.
        assert.ok(!barra.includes('data-acao="novo-cadastro"'), `${aba}: sem + Novo cadastro`)
        assert.equal((barra.match(/data-acao="incluir"/g) || []).length, 1, `${aba}: + Incluir`)
        assert.equal((barra.match(/data-selecao/g) || []).length, 1, `${aba}: a barra da direita (uma peça só)`)
        {
          const inc = /<button[^>]*data-acao="incluir"[^>]*>/.exec(barra)[0]
          assert.match(inc, /class="btn btn-sm h-7 py-0"/, 'branco')
          assert.equal(/\sdisabled\b/.test(inc), role !== 'admin', `${aba}: + Incluir só do administrador`)
          assert.equal(inc.includes('title="Só administrador"'), role !== 'admin')
          const ord = ['data-acao="atualizar"', 'data-acao="incluir"', 'data-acao="selecionar-todos"', 'data-acao="excluir-selecionados"', 'data-contador'].map((t) => barra.indexOf(t))
          assert.ok(ord.every((i, k) => i > 0 && (k === 0 || i > ord[k - 1])), `${aba}: Atualizar | + Incluir | Selecionar todos | lixeira | contador`)
          const lixeira = /<button[^>]*data-acao="excluir-selecionados"[^>]*>/.exec(barra)[0]
          assert.match(lixeira, /\sdisabled\b/, 'sem marcadas: lixeira desligada')
          if (role !== 'admin') assert.match(lixeira, /title="Só administrador"/)
        }
        if (aba === 'categoria-venda') {
          // M-579: à direita, a peça da Categoria de venda: Selecionar todos | lixeira (desligada sem
          // seleção) | contador, depois do Incluir.
          const iSel = barra.indexOf('data-selecao')
          assert.ok(iSel > barra.indexOf('data-acao="incluir"'), 'a peça à direita')
          const direita = barra.slice(iSel)
          assert.ok(direita.indexOf('data-acao="selecionar-todos"') < direita.indexOf('data-acao="excluir-selecionados"'))
          assert.ok(direita.indexOf('data-acao="excluir-selecionados"') < direita.indexOf('data-contador'))
          assert.match(direita, /<button[^>]*disabled[^>]*data-acao="excluir-selecionados"/, 'lixeira desligada sem seleção')
          assert.match(direita, /data-contador[^>]*>\s*4 categorias · 0 selecionadas/)
          assert.doesNotMatch(direita, /data-acao="limpar-selecao"/, 'sem "×" sem seleção')
          const todos = /<input[^>]*data-acao="selecionar-todos"[^>]*>/.exec(direita)[0]
          assert.equal(/\sdisabled\b/.test(todos), role !== 'admin', `Selecionar todos (${role})`)
          assert.equal(direita.includes('title="Só administrador"'), role !== 'admin', 'a dica para quem não é administrador')
          assert.match(barra, /class="ml-auto flex items-center gap-2 mr-\[max\(0px,calc\(100%_-_48rem\)\)\]" data-selecao/, 'termina na borda direita da tabela')
        }
        assert.ok(h.indexOf('data-cadastros-barra') < h.indexOf('<table'), 'a barra antes da tabela')
      }
    }
    // Produtos modelo
    {
      const h = await paginaHtml({ aba: 'produtos-modelo' })
      cab(h)
      semBorda(h)
      assert.match(h, /<div class="rounded border-\[0\.75px\] overflow-x-auto lg:overflow-auto lg:max-h-\[max\(240px,calc\(100vh-340px\)\)\] max-w-3xl">/)
      // M-551: a caixinha na frente e sem Ações; clicar na linha abre o lápis (administrador).
      const t = ths(h)
      assert.deepEqual(t.map((x) => x.texto), ['', 'Centro de custo', 'Nome'])
      assert.ok(t[0].cls.includes('w-8') && t[0].cls.includes('px-2'), 'a caixinha na frente')
      assert.ok(esquerdaDados(t[1].cls), 'Centro de custo à esquerda')
      assert.ok(centro(t[2].cls), 'Nome no centro')
      const l = linhaHtml(h, 'M1 Listrada')
      assert.deepEqual(l.tr, ['h-[34px]', 'cursor-pointer'])
      assert.deepEqual(l.tds.map((x) => x.texto), ['', 'Mala', 'M1 Listrada'])
      assert.ok(l.tds[0].cls.includes('text-center'), 'caixinha no centro da coluna')
      const cx = caixinha(l.tds[0].html)
      assert.match(cx, /type="checkbox"/)
      assert.match(cx, /aria-label="Selecionar M1 Listrada"/)
      assert.doesNotMatch(cx, /\sdisabled\b|\schecked\b/, 'administrador: livre, desmarcada')
      assert.ok(esquerdaDados(l.tds[1].cls), '"Mala" à esquerda')
      assert.ok(centro(l.tds[2].cls) && !l.tds[2].cls.includes('text-xs'), '"M1 Listrada" no centro, 12px da classe comum')
      assert.ok(!l.tds[2].cls.includes('font-medium'), '12px/400')
      assert.doesNotMatch(tabela(h), /data-acao="editar"|data-acao="excluir"|data-coluna="acoes"/, 'sem lápis, lixeira nem Ações')
      assert.match(h, /data-contador[^>]*>\s*4 modelos · 0 selecionados/, 'masculino')
    }
    // Produtos composição
    {
      const h = await paginaHtml({ aba: 'produtos-composicao' })
      cab(h)
      semBorda(h)
      assert.deepEqual(ths(h).map((x) => x.texto), ['', 'Centro de custo', 'Nome', 'Estrutura'])
      assert.ok(centro(ths(h)[3].cls), 'Estrutura no centro')
      const l = linhaHtml(h, 'Kit 10')
      assert.deepEqual(l.tds.map((x) => x.texto), ['', 'Celular', 'Kit 10', '+a003+a019+a020'])
      assert.ok(esquerdaDados(l.tds[1].cls))
      assert.ok(centro(l.tds[2].cls) && centro(l.tds[3].cls), '"Kit 10" e a estrutura no centro')
      assert.ok(!l.tds[3].cls.includes('font-mono') && !l.tds[3].cls.includes('text-xs'), 'letra do sistema 12px (M-241)')
      assert.match(h, /data-contador[^>]*>\s*4 composições · 0 selecionadas/)
      // A ordem das linhas: por centro e nome, com o número na ordem.
      const nomes = [...h.matchAll(/data-cadastro="([^"]+)"/g)].map((m) => m[1])
      assert.deepEqual(nomes, ['Kit 1', 'Kit 2', 'Kit 10', 'Kit 1'])
      const vazia = h.slice(h.lastIndexOf('data-cadastro="Kit 1"'))
      assert.match(vazia, /data-coluna="estrutura">—<\/td>/, 'sem estrutura: "—"')
    }
    // Tabela sem centro (Produtos cor; e Tag de envio, quem só vê): o Nome à esquerda
    for (const [aba, nome, role] of [['produtos-cor', 'Vermelho', 'admin'], ['tag-envio', '.sp', 'user']]) {
      const h = await paginaHtml({ aba, role, extra: [cad('k1', 'tcor', 'Cor', 'cor', 'Vermelho')] })
      cab(h)
      semBorda(h)
      const t = ths(h)
      assert.deepEqual(t.map((x) => x.texto), ['', 'Nome'])
      assert.ok(esquerdaDados(t[1].cls), `${aba}: Nome à esquerda`)
      const l = linhaHtml(h, nome)
      assert.equal(l.tds.length, 2)
      assert.ok(esquerdaDados(l.tds[1].cls), `${aba}: "${nome}" à esquerda`)
      // M-551: quem não é administrador vê a caixinha desligada, com a dica, e a linha não abre.
      const cx = caixinha(l.tds[0].html)
      assert.equal(/\sdisabled\b/.test(cx), role === 'user', `${aba}: caixinha ${role}`)
      assert.equal(l.tds[0].html.includes('title="Só administrador"'), role === 'user')
      assert.deepEqual(l.tr, role === 'user' ? ['h-[34px]'] : ['h-[34px]', 'cursor-pointer'])
      assert.doesNotMatch(tabela(h), /data-acao=/, `${aba}: sem lápis e lixeira na tabela`)
    }
    // M-551: os contadores das seis sub-abas (os dados falsos deste teste).
    for (const [aba, texto] of [
      ['produtos-categoria', '2 categorias · 0 selecionadas'],
      ['produtos-condicoes', '2 condições · 0 selecionadas'],
      ['produtos-cor', '0 cores · 0 selecionadas'],
      ['tag-envio', '2 tags · 0 selecionadas'],
    ]) {
      const h = await paginaHtml({ aba })
      assert.match(h, new RegExp(`data-contador[^>]*>\\s*${texto}`), aba)
      assert.doesNotMatch(h, /data-acao="limpar-selecao"/, `${aba}: sem marcadas, sem o ×`)
    }
    // Categoria de venda: "Queima de estoque" inativa fica cinza, no centro, com a marca.
    // M-579: a caixinha de seleção na 1ª coluna (no centro), o Centro de custo à esquerda e sem Ações.
    const esquerdaDepoisDaSelecao = (cls) => cls.includes('px-2') && cls.includes('text-left') && !cls.includes('text-center')
    {
      const h = await paginaHtml({ aba: 'categoria-venda' })
      semBorda(h)
      const l = linhaHtml(h, 'Queima de estoque')
      assert.ok(l.tds[0].cls.includes('text-center'), 'a caixinha no centro')
      assert.match(l.tds[0].html, /<input type="checkbox" class="size-4 align-middle accent-primary cursor-pointer"[^>]*aria-label="Selecionar Mala › Queima de estoque"/)
      assert.ok(esquerdaDepoisDaSelecao(l.tds[1].cls) && centro(l.tds[2].cls))
      assert.ok(l.tds[2].cls.includes('text-muted-foreground'))
      assert.match(l.tds[2].html, /data-marca="inativa">inativa<\/span>/)
      assert.ok(l.tr.includes('cursor-pointer'), 'clicar na linha edita (administrador)')
      // M-323: sem o campo em nenhuma linha, a tabela de antes (M-579: sem Ações).
      assert.deepEqual(ths(h).map((x) => x.texto), ['', 'Centro de custo', 'Nome'])
      assert.doesNotMatch(tabela(h), /margem-minima|data-coluna="acoes"|data-acao="editar"|data-acao="excluir"/)
      const u = await paginaHtml({ aba: 'categoria-venda', role: 'user' })
      const lu = linhaHtml(u, 'Queima de estoque')
      assert.ok(!lu.tr.includes('cursor-pointer'), 'quem não é administrador: a linha não abre')
      assert.match(lu.tds[0].html, /<input[^>]*disabled[^>]*>/, 'caixinha desligada')
    }
    // M-323: com o campo — Centro de custo | Nome | Obedece a margem mínima | Ações; a caixinha pelo
    // valor (inativa também), "—" sem valor; administrador destravada, os outros travada.
    {
      const extra = [
        venda('v1', 'Robusto', 'Celular', { obedece_margem_minima: true }),
        venda('v2', 'Avulso', 'Celular', { obedece_margem_minima: false }),
        venda('v3', 'Velha', 'Mala', { ativa: false, obedece_margem_minima: false }),
        venda('v4', 'Salvado', 'Mala', { ativa: false, obedece_margem_minima: true }),
      ]
      const caixinha = (html) => /<input\b[^>]*>/.exec(html)?.[0] ?? null
      for (const role of ['admin', 'user']) {
        const h = await paginaHtml({ aba: 'categoria-venda', role, extra })
        cab(h)
        semBorda(h)
        const t = ths(h)
        assert.deepEqual(t.map((x) => x.texto), ['', 'Centro de custo', 'Nome', 'Obedece a margem mínima'])
        assert.ok(centro(t[3].cls) && t[3].cls.includes('w-[190px]') && t[3].cls.includes('whitespace-nowrap'), '190px, no centro, numa linha')
        for (const [nome, marcada] of [['Robusto', true], ['Avulso', false], ['Velha', false], ['Salvado', true]]) {
          const l = linhaHtml(h, nome)
          assert.equal(l.tds.length, 4)
          assert.ok(centro(l.tds[3].cls), `${nome}: no centro`)
          const cx = caixinha(l.tds[3].html)
          assert.ok(cx, `${nome}: caixinha`)
          assert.match(cx, /type="checkbox"/)
          assert.match(cx, /class="size-4 align-middle accent-primary"/, '16px na cor do tema')
          assert.equal(/\schecked\b/.test(cx), marcada, `${nome}: ${marcada ? 'marcada' : 'desmarcada'}`)
          assert.equal(/\sdisabled\b/.test(cx), role !== 'admin', `${nome}: ${role}`)
          assert.doesNotMatch(cx, /title=/, 'sem dica')
        }
        // As linhas de antes, sem o campo: "—".
        const apple = linhaHtml(h, 'Apple')
        assert.equal(apple.tds[3].texto, '—')
        assert.equal(caixinha(apple.tds[3].html), null)
      }
      // Outras sub-abas: nada muda, mesmo com o campo nas Categorias de venda.
      for (const aba of ['tag-envio', 'produtos-modelo']) {
        const h = await paginaHtml({ aba, extra })
        assert.ok(!ths(h).some((x) => x.texto === 'Obedece a margem mínima'), aba)
      }
    }
    // M-361: Tag de envio com o servidor que guarda a cidade — Nome | Cidade | Ações; o Nome à
    // esquerda, a Cidade no centro ("—" vazia), sem largura própria; a largura da tabela não muda;
    // os outros cadastros sem a coluna; sem `tag_com_cidade`, como antes.
    {
      const extra = [cad('c5', 't2', 'Tag de envio', 'tag_envio', '.cd', { cidade: 'Saltinho' })]
      for (const role of ['admin', 'user']) {
        const h = await paginaHtml({ aba: 'tag-envio', role, extra, comCidade: true })
        cab(h)
        semBorda(h)
        const t = ths(h)
        // M-551: a caixinha na frente e sem Ações.
        assert.deepEqual(t.map((x) => x.texto), ['', 'Nome', 'Cidade'])
        assert.ok(esquerdaDados(t[1].cls), 'Nome à esquerda')
        assert.ok(centro(t[2].cls), 'Cidade no centro')
        assert.ok(!t[2].cls.some((c) => /^w-/.test(c)), 'Cidade sem largura própria')
        const cd = linhaHtml(h, '.cd')
        assert.deepEqual(cd.tds.map((x) => x.texto), ['', '.cd', 'Saltinho'])
        assert.ok(esquerdaDados(cd.tds[1].cls) && centro(cd.tds[2].cls), '".cd" à esquerda, "Saltinho" no centro')
        assert.ok(!cd.tds[2].cls.includes('text-xs') && !cd.tds[2].cls.includes('font-medium'), '12px/400 da classe comum')
        assert.equal(linhaHtml(h, '.sp').tds[2].texto, '—', 'vazia: "—"')
        assert.match(h, /<div class="rounded border-\[0\.75px\] overflow-x-auto lg:overflow-auto lg:max-h-\[max\(240px,calc\(100vh-340px\)\)\] max-w-3xl">/, 'a largura não muda')
      }
      for (const aba of ['produtos-cor', 'produtos-composicao', 'categoria-venda']) {
        const o = await paginaHtml({ aba, extra, comCidade: true })
        assert.ok(!ths(o).some((x) => x.texto === 'Cidade'), aba)
        assert.doesNotMatch(tabela(o), /data-coluna="cidade"/, aba)
      }
      const antes = await paginaHtml({ aba: 'tag-envio', extra })
      assert.deepEqual(ths(antes).map((x) => x.texto), ['', 'Nome'], 'sem tag_com_cidade: como antes (M-551: caixinha e sem Ações)')
      assert.doesNotMatch(tabela(antes), /data-coluna="cidade"/)
    }
  }
  // M-323: Categoria de venda — "Obedece a margem mínima". O exemplo de 03/12: 18 categorias, 12
  // marcadas e 6 desmarcadas (Avulso e Salvado de Celular, Eletro e Mala); "Queima de estoque" de
  // Mala inativa (e marcada).
  {
    const CENTROS_M = ['Celular', 'Eletro', 'Mala']
    const NOMES_M = ['Apple', 'Avulso', 'Diversos', 'Queima de estoque', 'Regular', 'Salvado']
    // Linhas novas a cada GET (o clique muda a linha carregada).
    const vendas18 = () => CENTROS_M.flatMap((centro, i) => NOMES_M.map((nome, j) => venda(`v${i}${j}`, nome, centro, {
      obedece_margem_minima: nome !== 'Avulso' && nome !== 'Salvado',
      ...(centro === 'Mala' && nome === 'Queima de estoque' ? { ativa: false } : {}),
    })))
    const comMargem = (extra = {}) => ({
      'GET /api/produto-cadastros': () => Promise.resolve({
        tipos: TIPOS,
        cadastros: [...CADS.filter((c) => c.tipo_chave !== 'categoria_venda'), ...vendas18()],
        centros_custo: CENTROS,
      }),
      ...extra,
    })
    const ev = (checked) => ({ target: { checked } })
    const patches = (calls) => calls.filter((c) => c.method === 'PATCH')

    // A coluna só na Categoria de venda; lá a contagem de colunas soma 1 (linha de aviso em 4).
    for (const [rota, , chave] of SUBABAS) {
      const { p } = await pagina({ aba: rota, respostas: comMargem() })
      const ehAbaVenda = chave === 'categoria_venda'
      assert.equal(p.margemNoServidor.value, true)
      assert.equal(p.abaComMargem.value, ehAbaVenda, rota)
      const comCentro = ['categoria_venda', 'categoria', 'composicao', 'modelo'].includes(chave)
      assert.equal(p.colunas.value, (comCentro ? 3 : 2) + (chave === 'composicao' ? 1 : 0) + (ehAbaVenda ? 1 : 0), rota)
      if (!ehAbaVenda) assert.ok(!p.linhasExcel()[0].includes('Obedece a margem mínima'), `${rota}: Excel sem a coluna`)
    }
    {
      const { p } = await pagina({ aba: 'categoria-venda', respostas: comMargem() })
      assert.equal(p.colunas.value, 4)
      // Sem linha nos filtros: o aviso ocupa as 4 colunas (o Layout não ganha filtro novo).
      assert.deepEqual(p.FILTROS_LAYOUT.value.map((f) => f.titulo), ['Centro de custo', 'Nome'])
      p.marcarFiltro('nome', false)
      assert.deepEqual(p.cadastrosVisiveis.value, [])
      assert.equal(p.colunas.value, 4)
      // 12 marcadas e 6 desmarcadas, na ordem da tela; a inativa também tem o valor dela.
      const linhas = p.linhasDaAba.value
      assert.equal(linhas.length, 18)
      assert.equal(linhas.filter((c) => c.obedece_margem_minima === true).length, 12)
      assert.deepEqual(
        linhas.filter((c) => c.obedece_margem_minima === false).map((c) => `${c.centro_custo} ${c.nome}`),
        ['Celular Avulso', 'Celular Salvado', 'Eletro Avulso', 'Eletro Salvado', 'Mala Avulso', 'Mala Salvado'],
      )
      const inativa = linhas.find((c) => c.ativa === false)
      assert.deepEqual([inativa.centro_custo, inativa.nome, inativa.obedece_margem_minima], ['Mala', 'Queima de estoque', true])
      // Excel: a coluna depois do Nome, com "Sim" / "Não"; o resto igual.
      const x = p.linhasExcel()
      assert.deepEqual(x[0], ['Centro de custo', 'Nome', 'Obedece a margem mínima'])
      assert.deepEqual(x.slice(1, 7), [
        ['Celular', 'Apple', 'Sim'], ['Celular', 'Avulso', 'Não'], ['Celular', 'Diversos', 'Sim'],
        ['Celular', 'Queima de estoque', 'Sim'], ['Celular', 'Regular', 'Sim'], ['Celular', 'Salvado', 'Não'],
      ])
      assert.ok(x.some((r) => r.join('|') === 'Mala|Queima de estoque inativa|Sim'))
      assert.equal(x.filter((r) => r[2] === 'Sim').length, 12)
      assert.equal(x.filter((r) => r[2] === 'Não').length, 6)
      // Sem valor numa linha (as outras com valor): "—".
      p.cadastros.value = [...p.cadastros.value, venda('v99', 'Nova', 'Eletro', { obedece_margem_minima: null })]
      assert.deepEqual(p.linhasExcel().find((r) => r[1] === 'Nova'), ['Eletro', 'Nova', '—'])
    }

    // Administrador: o clique grava na hora, um PATCH só com a chave; enquanto grava, a coluna toda
    // trava (outro clique não envia nada e volta); deu certo, a linha fica com o valor devolvido.
    {
      let soltar = null
      const falha = 'Não deu para gravar a marca.'
      const { p, calls } = await pagina({
        aba: 'categoria-venda',
        respostas: comMargem({
          'PATCH /api/produto-cadastros/categorias-venda/v01': () => new Promise((r) => { soltar = r }),
          'PATCH /api/produto-cadastros/categorias-venda/v00': erro(409, { code: 'falhou', mensagem: falha }),
        }),
      })
      const linha = (id) => p.cadastros.value.find((c) => c.id === id)
      assert.equal(p.margemTravada.value, false)
      const e1 = ev(true)
      const gravando = p.alternarMargem(linha('v01'), e1) // Celular Avulso: marcar
      assert.equal(p.margemSalvando.value, 'v01')
      assert.equal(p.margemTravada.value, true, 'enquanto grava, a coluna toda trava')
      const e2 = ev(false)
      await p.alternarMargem(linha('v00'), e2)
      assert.equal(e2.target.checked, true, 'clique durante a gravação volta ao que era')
      assert.deepEqual(patches(calls), [
        { url: '/api/produto-cadastros/categorias-venda/v01', method: 'PATCH', body: { obedece_margem_minima: true } },
      ], 'um PATCH só, só com a chave')
      soltar({ id: 'v01', nome: 'Avulso', obedece_margem_minima: true })
      await gravando
      assert.equal(p.margemTravada.value, false)
      assert.equal(linha('v01').obedece_margem_minima, true, 'a linha fica com o valor devolvido')
      assert.equal(e1.target.checked, true)
      assert.equal(p.error.value, null, 'sem mensagem de sucesso')
      assert.equal(p.cadAberto.value, false, 'sem confirmação')
      // Erro: a caixinha volta ao que era e a mensagem do servidor vai para a faixa vermelha.
      const e3 = ev(false)
      await p.alternarMargem(linha('v00'), e3) // Celular Apple: desmarcar
      assert.equal(e3.target.checked, true, 'erro: a caixinha volta')
      assert.equal(linha('v00').obedece_margem_minima, true)
      assert.equal(p.error.value, falha)
      assert.equal(p.margemTravada.value, false)
      // A próxima gravação limpa a faixa.
      const e4 = ev(false)
      const g2 = p.alternarMargem(linha('v01'), e4)
      assert.equal(p.error.value, null, 'a próxima gravação tira a mensagem')
      soltar({ id: 'v01', obedece_margem_minima: false })
      await g2
      assert.equal(linha('v01').obedece_margem_minima, false)
      assert.equal(e4.target.checked, false)
      // O Atualizar também limpa.
      await p.alternarMargem(linha('v00'), ev(false))
      assert.equal(p.error.value, falha)
      await p.load()
      assert.equal(p.error.value, null, 'o Atualizar tira a mensagem')
      assert.equal(patches(calls).length, 4)
      assert.ok(patches(calls).every((c) => Object.keys(c.body).join() === 'obedece_margem_minima'))
    }

    // Quem não é administrador: vê a coluna, a caixinha travada; o clique não envia nada.
    {
      const { p, calls } = await pagina({ role: 'user', aba: 'categoria-venda', respostas: comMargem() })
      assert.equal(p.abaComMargem.value, true)
      assert.equal(p.margemTravada.value, true)
      const e = ev(false)
      await p.alternarMargem(p.linhasDaAba.value[0], e)
      assert.equal(e.target.checked, true)
      assert.deepEqual(patches(calls), [])
    }

    // Novo cadastro: a caixinha marcada (travada no template) e o POST de sempre.
    {
      const { p, calls } = await pagina({ aba: 'categoria-venda', respostas: comMargem() })
      p.abrirCadastro()
      assert.equal(p.cadComMargem.value, true)
      assert.equal(p.cadMargem.value, true)
      p.cadCentro.value = 'r-mala'
      p.cadNome.value = 'Mochilas'
      await p.salvarCadastro()
      assert.deepEqual(calls.filter((c) => c.method === 'POST'), [
        { url: '/api/produto-cadastros/categorias-venda', method: 'POST', body: { centro_custo_id: 'r-mala', nome: 'Mochilas' } },
      ], 'o POST não muda')
      assert.equal(p.cadAberto.value, false)
    }

    // Editar: a caixinha com o valor da linha; o Salvar manda, num PATCH só, o que mudou.
    {
      const recusa = 'Já existe “Apple” em Celular.'
      const { p, calls } = await pagina({
        aba: 'categoria-venda',
        respostas: comMargem({
          'PATCH /api/produto-cadastros/categorias-venda/v12': erro(409, { code: 'nome_repetido', mensagem: recusa }),
        }),
      })
      const linha = (id) => p.cadastros.value.find((c) => c.id === id)
      const ultimo = () => patches(calls).at(-1)
      // só o nome (Celular Apple, marcada)
      p.abrirCadastro(linha('v00'))
      assert.equal(p.cadComMargem.value, true)
      assert.equal(p.cadMargem.value, true)
      p.cadNome.value = 'iPhone'
      await p.salvarCadastro()
      assert.deepEqual(ultimo(), { url: '/api/produto-cadastros/categorias-venda/v00', method: 'PATCH', body: { nome: 'iPhone' } })
      assert.equal(p.cadAberto.value, false)
      // só a caixinha (Celular Diversos)
      p.abrirCadastro(linha('v02'))
      p.cadMargem.value = false
      await p.salvarCadastro()
      assert.deepEqual(ultimo(), { url: '/api/produto-cadastros/categorias-venda/v02', method: 'PATCH', body: { obedece_margem_minima: false } })
      // os dois (Celular Salvado, desmarcada)
      p.abrirCadastro(linha('v05'))
      assert.equal(p.cadMargem.value, false, 'o valor da linha')
      p.cadMargem.value = true
      p.cadNome.value = 'Salvados'
      await p.salvarCadastro()
      assert.deepEqual(ultimo(), {
        url: '/api/produto-cadastros/categorias-venda/v05', method: 'PATCH', body: { nome: 'Salvados', obedece_margem_minima: true },
      })
      // nada mudou (ou marcou e desmarcou): como antes, só o nome
      p.abrirCadastro(linha('v04'))
      p.cadMargem.value = false
      p.cadMargem.value = true
      await p.salvarCadastro()
      assert.deepEqual(ultimo(), { url: '/api/produto-cadastros/categorias-venda/v04', method: 'PATCH', body: { nome: 'Regular' } })
      // Cancelar: nada vai; reabrindo, o valor da linha
      const antes = patches(calls).length
      p.abrirCadastro(linha('v01'))
      p.cadMargem.value = true
      p.fecharCadastro()
      assert.equal(patches(calls).length, antes, 'Cancelar não grava')
      p.abrirCadastro(linha('v01'))
      assert.equal(p.cadMargem.value, false)
      p.fecharCadastro()
      // erro: como hoje, a janela fica aberta com a frase do servidor
      p.abrirCadastro(linha('v12')) // Eletro Diversos
      p.cadMargem.value = false
      p.cadNome.value = 'Apple'
      await p.salvarCadastro()
      assert.deepEqual(ultimo().body, { nome: 'Apple', obedece_margem_minima: false })
      assert.equal(p.cadErro.value, recusa)
      assert.equal(p.cadAberto.value, true)
    }

    // Sem o campo em nenhuma linha (servidor ainda sem ele): tela, janelas e Excel como antes.
    {
      const { p, calls } = await pagina({ aba: 'categoria-venda' })
      assert.equal(p.margemNoServidor.value, false)
      assert.equal(p.abaComMargem.value, false)
      assert.equal(p.colunas.value, 3)
      assert.deepEqual(p.linhasExcel()[0], ['Centro de custo', 'Nome'])
      p.abrirCadastro()
      assert.equal(p.cadComMargem.value, false)
      p.abrirCadastro(linhaDe('s4'))
      assert.equal(p.cadComMargem.value, false)
      p.cadMargem.value = true // nem aparece: não vai
      await p.salvarCadastro()
      assert.deepEqual(patches(calls).at(-1), { url: '/api/produto-cadastros/categorias-venda/s4', method: 'PATCH', body: { nome: 'Diversos' } })
    }
  }
  // M-361: Tag de envio — a Cidade. O exemplo de 03/12 depois da carga: .cd Saltinho e .sp São
  // Bernardo do Campo; .ci, .dv, .pi e .ra vazias ("—").
  {
    const SBC = 'São Bernardo do Campo'
    const TAGS6 = [['g1', '.cd', 'Saltinho'], ['g2', '.ci', null], ['g3', '.dv', null], ['g4', '.pi', null], ['g5', '.ra', null], ['g6', '.sp', SBC]]
    // Linhas novas a cada GET (o Salvar relê a lista).
    const tags6 = () => TAGS6.map(([id, nome, cidade]) => cad(id, 't2', 'Tag de envio', 'tag_envio', nome, { cidade }))
    const comCidade = (extra = {}) => ({
      'GET /api/produto-cadastros': () => Promise.resolve({
        tipos: TIPOS,
        cadastros: [...CADS.filter((c) => c.tipo_chave !== 'tag_envio').map((c) => ({ ...c, cidade: null })), ...tags6()],
        centros_custo: CENTROS,
        tag_com_cidade: true,
      }),
      ...extra,
    })
    const posts = (calls) => calls.filter((c) => c.method === 'POST')
    const patches = (calls) => calls.filter((c) => c.method === 'PATCH')

    // A coluna e o campo só na Tag de envio; lá a contagem de colunas soma 1. Os outros cadastros
    // (colunas, janelas, Excel) ficam como estão.
    for (const [rota, , chave] of SUBABAS) {
      const { p } = await pagina({ aba: rota, respostas: comCidade() })
      const ehTag = chave === 'tag_envio'
      assert.equal(p.tagComCidade.value, true)
      assert.equal(p.abaComCidade.value, ehTag, rota)
      const comCentro = ['categoria_venda', 'categoria', 'composicao', 'modelo'].includes(chave)
      assert.equal(p.colunas.value, (comCentro ? 3 : 2) + (chave === 'composicao' ? 1 : 0) + (ehTag ? 1 : 0), rota)
      if (!ehTag) assert.ok(!p.linhasExcel()[0].includes('Cidade'), `${rota}: Excel sem a coluna`)
      p.abrirCadastro()
      assert.equal(p.cadComCidade.value, ehTag, `${rota}: o campo só na Tag de envio`)
    }
    {
      const { p } = await pagina({ aba: 'tag-envio', respostas: comCidade() })
      assert.equal(p.colunas.value, 3, 'Nome | Cidade | Ações')
      // O Layout não ganha filtro; sem linha nos filtros, o aviso ocupa as 3 colunas.
      assert.deepEqual(p.FILTROS_LAYOUT.value.map((f) => f.titulo), ['Nome'])
      p.marcarFiltro('nome', false)
      assert.deepEqual(p.cadastrosVisiveis.value, [])
      assert.equal(p.colunas.value, 3)
      // Excel: Nome | Cidade, "—" vazia.
      assert.deepEqual(p.linhasExcel(), [
        ['Nome', 'Cidade'],
        ['.cd', 'Saltinho'], ['.ci', '—'], ['.dv', '—'], ['.pi', '—'], ['.ra', '—'], ['.sp', SBC],
      ])
    }

    // M-869: o Fornecedor da Tag de envio. Sem `tag_com_fornecedor` (servidor antigo), nada muda:
    // é o que todos os blocos acima provam. Com ele: Nome | Cidade | Fornecedor, o Excel ganha a
    // coluna, a janela lê a lista, e o Salvar manda o fornecedor só quando mudou (vazio vai null).
    {
      const FORN = [{ id: 'f1', nome: 'mega' }, { id: 'f2', nome: 'Armazém Sul' }]
      const EMPRESAS = [{ id: 'c2', apelido: 'zinco-inventada' }, { id: 'c1', apelido: 'alfa-inventada' }]
      const comFornecedor = (extra = {}) => ({
        'GET /api/produto-cadastros': () => Promise.resolve({
          tipos: TIPOS,
          cadastros: [
            ...CADS.filter((c) => c.tipo_chave !== 'tag_envio'),
            ...TAGS6.map(([id, nome, cidade]) => cad(id, 't2', 'Tag de envio', 'tag_envio', nome, {
              cidade,
              fornecedor_id: nome === '.cd' ? 'f1' : null,
              fornecedor_nome: nome === '.cd' ? 'mega' : null,
              // M-1106: a Empresa pagadora (o apelido).
              company_id: nome === '.cd' ? 'c1' : null,
              empresa_nome: nome === '.cd' ? 'alfa-inventada' : null,
            })),
          ],
          centros_custo: CENTROS,
          tag_com_cidade: true,
          tag_com_fornecedor: true,
        }),
        'GET /api/produto-cadastros/fornecedores': () => Promise.resolve(FORN),
        'GET /api/companies': () => Promise.resolve(EMPRESAS),
        ...extra,
      })
      const leituras = (calls) => calls.filter((c) => c.url === '/api/produto-cadastros/fornecedores')
      const leiturasEmp = (calls) => calls.filter((c) => c.url === '/api/companies')
      for (const [rota, , chave] of SUBABAS) {
        const { p, calls } = await pagina({ aba: rota, respostas: comFornecedor() })
        const ehTag = chave === 'tag_envio'
        assert.equal(p.abaComFornecedor.value, ehTag, rota)
        if (!ehTag) assert.ok(!p.linhasExcel()[0].includes('Parceiro'), `${rota}: Excel sem a coluna`)
        p.abrirCadastro()
        await new Promise((r) => setTimeout(r, 0))
        assert.equal(p.cadComFornecedor.value, ehTag, `${rota}: o campo só na Tag de envio`)
        assert.equal(leituras(calls).length, ehTag ? 1 : 0, `${rota}: a lista só é lida na Tag de envio`)
        assert.equal(p.abaComEmpresa.value, ehTag, `${rota}: M-1106 a Empresa pagadora só na Tag de envio`)
        assert.equal(leiturasEmp(calls).length, ehTag ? 1 : 0, `${rota}: M-1106 as empresas só na Tag de envio`)
      }
      const { p, calls } = await pagina({ aba: 'tag-envio', respostas: comFornecedor() })
      assert.equal(p.colunas.value, 5, 'Seleção | Nome | Cidade | Fornecedor | Empresa pagadora')
      assert.deepEqual(p.linhasExcel(), [
        ['Nome', 'Cidade', 'Parceiro', 'Empresa pagadora'],
        ['.cd', 'Saltinho', 'mega', 'alfa-inventada'], ['.ci', '—', '—', '—'], ['.dv', '—', '—', '—'], ['.pi', '—', '—', '—'], ['.ra', '—', '—', '—'], ['.sp', SBC, '—', '—'],
      ])
      const linha = (id) => p.cadastros.value.find((c) => c.id === id)
      // Novo: vazio; escolhido, vai o id; sem escolher, o POST de sempre.
      p.abrirCadastro()
      await new Promise((r) => setTimeout(r, 0))
      assert.equal(p.cadFornecedor.value, '')
      assert.deepEqual(p.fornecedoresDoCampo.value.map((f) => f.nome), ['Armazém Sul', 'mega'], 'de A a Z')
      p.cadNome.value = '.sa'
      p.cadFornecedor.value = 'f2'
      await p.salvarCadastro()
      assert.deepEqual(posts(calls).at(-1).body, { tipo_id: 't2', nome: '.sa', fornecedor_id: 'f2' })
      p.abrirCadastro()
      p.cadNome.value = '.us'
      await p.salvarCadastro()
      assert.deepEqual(posts(calls).at(-1).body, { tipo_id: 't2', nome: '.us' })
      // Lápis: abre com o da linha; sem mexer, não vai; trocar manda o id; esvaziar manda null.
      p.abrirCadastro(linha('g1'))
      assert.equal(p.cadFornecedor.value, 'f1')
      await p.salvarCadastro()
      assert.deepEqual(patches(calls).at(-1).body, { tipo_id: 't2', nome: '.cd', confirmar: false })
      p.abrirCadastro(linha('g1'))
      p.cadFornecedor.value = 'f2'
      await p.salvarCadastro()
      assert.deepEqual(patches(calls).at(-1).body, { tipo_id: 't2', nome: '.cd', confirmar: false, fornecedor_id: 'f2' })
      p.abrirCadastro(linha('g1'))
      p.cadFornecedor.value = ''
      await p.salvarCadastro()
      assert.deepEqual(patches(calls).at(-1).body, { tipo_id: 't2', nome: '.cd', confirmar: false, fornecedor_id: null })
      // O fornecedor da linha que saiu do cadastro Financeiro continua na lista da janela.
      linha('g2').fornecedor_id = 'f9'
      linha('g2').fornecedor_nome = 'antigo'
      p.abrirCadastro(linha('g2'))
      await new Promise((r) => setTimeout(r, 0))
      assert.deepEqual(p.fornecedoresDoCampo.value.map((f) => f.nome), ['antigo', 'Armazém Sul', 'mega'])
      // Na tela: a coluna depois da Cidade.

      // M-1106: a Empresa pagadora, como o Parceiro: A–Z pelo apelido; Novo só com escolhida; lápis só se mudar.
      p.abrirCadastro()
      await new Promise((r) => setTimeout(r, 0))
      assert.equal(p.cadEmpresa.value, '')
      assert.deepEqual(p.empresasDoCampo.value.map((e) => e.nome), ['alfa-inventada', 'zinco-inventada'], 'de A a Z, pelo apelido')
      p.cadNome.value = '.sb'
      p.cadEmpresa.value = 'c2'
      await p.salvarCadastro()
      assert.deepEqual(posts(calls).at(-1).body, { tipo_id: 't2', nome: '.sb', company_id: 'c2' })
      p.abrirCadastro(linha('g1'))
      assert.equal(p.cadEmpresa.value, 'c1', 'abre com a da linha')
      await p.salvarCadastro()
      assert.ok(!('company_id' in patches(calls).at(-1).body), 'sem mexer, não vai')
      p.abrirCadastro(linha('g1'))
      p.cadEmpresa.value = 'c2'
      await p.salvarCadastro()
      assert.deepEqual(patches(calls).at(-1).body, { tipo_id: 't2', nome: '.cd', confirmar: false, company_id: 'c2' })
      p.abrirCadastro(linha('g1'))
      p.cadEmpresa.value = ''
      await p.salvarCadastro()
      assert.deepEqual(patches(calls).at(-1).body, { tipo_id: 't2', nome: '.cd', confirmar: false, company_id: null })
      // A da linha que não veio na lista continua no campo.
      linha('g2').company_id = 'c9'
      linha('g2').empresa_nome = 'outra-inventada'
      p.abrirCadastro(linha('g2'))
      await new Promise((r) => setTimeout(r, 0))
      assert.deepEqual(p.empresasDoCampo.value.map((e) => e.nome), ['alfa-inventada', 'outra-inventada', 'zinco-inventada'])
    }

    // Novo cadastro: o campo vazio; preenchido, vai sem os espaços das pontas; vazio (ou só
    // espaços), o POST de sempre.
    {
      const { p, calls } = await pagina({ aba: 'tag-envio', respostas: comCidade() })
      p.abrirCadastro()
      assert.equal(p.cadComCidade.value, true)
      assert.equal(p.cadCidade.value, '')
      p.cadNome.value = '.sa'
      p.cadCidade.value = '  Saltinho  '
      await p.salvarCadastro()
      assert.deepEqual(posts(calls).at(-1), { url: '/api/produto-cadastros', method: 'POST', body: { tipo_id: 't2', nome: '.sa', cidade: 'Saltinho' } })
      assert.equal(p.cadAberto.value, false)
      p.abrirCadastro()
      assert.equal(p.cadCidade.value, '', 'abre vazio')
      p.cadNome.value = '.us'
      p.cadCidade.value = '   '
      await p.salvarCadastro()
      assert.deepEqual(posts(calls).at(-1).body, { tipo_id: 't2', nome: '.us' })
    }

    // Lápis: o campo com a cidade da linha; a cidade só vai quando mudou (vazia vai null).
    {
      const recusa = 'Já existe “.cd” em Tag de envio.'
      const { p, calls } = await pagina({
        aba: 'tag-envio',
        respostas: comCidade({ 'PATCH /api/produto-cadastros/g6': erro(409, { code: 'nome_repetido', mensagem: recusa }) }),
      })
      const linha = (id) => p.cadastros.value.find((c) => c.id === id)
      // só a cidade (.ci, vazia)
      p.abrirCadastro(linha('g2'))
      assert.equal(p.cadComCidade.value, true)
      assert.equal(p.cadCidade.value, '')
      p.cadCidade.value = ' Campinas '
      await p.salvarCadastro()
      assert.deepEqual(patches(calls).at(-1), {
        url: '/api/produto-cadastros/g2', method: 'PATCH', body: { tipo_id: 't2', nome: '.ci', confirmar: false, cidade: 'Campinas' },
      })
      // só o nome: a cidade não vai (o servidor a mantém)
      p.abrirCadastro(linha('g1'))
      assert.equal(p.cadCidade.value, 'Saltinho')
      p.cadNome.value = '.cd2'
      await p.salvarCadastro()
      assert.deepEqual(patches(calls).at(-1).body, { tipo_id: 't2', nome: '.cd2', confirmar: false })
      // os dois
      p.abrirCadastro(linha('g1'))
      p.cadNome.value = '.cd3'
      p.cadCidade.value = 'Itu'
      await p.salvarCadastro()
      assert.deepEqual(patches(calls).at(-1).body, { tipo_id: 't2', nome: '.cd3', confirmar: false, cidade: 'Itu' })
      // apagar: vazia vai null
      p.abrirCadastro(linha('g1'))
      p.cadCidade.value = ' '
      await p.salvarCadastro()
      assert.deepEqual(patches(calls).at(-1).body, { tipo_id: 't2', nome: '.cd', confirmar: false, cidade: null })
      // recusa do servidor: como hoje, a janela fica aberta com a frase
      p.abrirCadastro(linha('g6'))
      assert.equal(p.cadCidade.value, SBC)
      p.cadNome.value = '.cd'
      p.cadCidade.value = 'Itu'
      await p.salvarCadastro()
      assert.deepEqual(patches(calls).at(-1).body, { tipo_id: 't2', nome: '.cd', confirmar: false, cidade: 'Itu' })
      assert.equal(p.cadErro.value, recusa)
      assert.equal(p.cadAberto.value, true)
    }

    // Lápis com troca de Tipo: o campo segue o Tipo escolhido, nos dois sentidos.
    {
      const { p, calls } = await pagina({ aba: 'tag-envio', respostas: comCidade() })
      p.abrirCadastro(p.cadastros.value.find((c) => c.id === 'g1'))
      assert.equal(p.cadComCidade.value, true)
      p.cadTipo.value = 'tcor'
      assert.equal(p.cadComCidade.value, false, 'Tag de envio → Cor: o campo sai')
      await p.salvarCadastro()
      assert.deepEqual(patches(calls).at(-1).body, { tipo_id: 'tcor', nome: '.cd', confirmar: false })
    }
    {
      const cor = cad('x1', 'tcor', 'Cor', 'cor', '.sa', { cidade: null })
      const { p, calls } = await pagina({ aba: 'produtos-cor', respostas: comCidade() })
      p.abrirCadastro(cor)
      assert.equal(p.cadComCidade.value, false)
      p.cadTipo.value = 't2'
      assert.equal(p.cadComCidade.value, true, 'Cor → Tag de envio: o campo aparece')
      p.cadCidade.value = 'Itu'
      await p.salvarCadastro()
      assert.deepEqual(patches(calls).at(-1).body, { tipo_id: 't2', nome: '.sa', confirmar: false, cidade: 'Itu' })
    }

    // Resposta sem `tag_com_cidade` (servidor antigo ou sem a tabela): tela, janela e Excel como antes.
    {
      const { p, calls } = await pagina({ aba: 'tag-envio' })
      assert.equal(p.tagComCidade.value, false)
      assert.equal(p.abaComCidade.value, false)
      assert.equal(p.colunas.value, 2)
      assert.deepEqual(p.linhasExcel()[0], ['Nome'])
      p.abrirCadastro()
      assert.equal(p.cadComCidade.value, false)
      p.cadNome.value = '.sa'
      p.cadCidade.value = 'Itu' // nem aparece: não vai
      await p.salvarCadastro()
      assert.deepEqual(posts(calls).at(-1).body, { tipo_id: 't2', nome: '.sa' })
      p.abrirCadastro(linhaDe('c2'))
      p.cadCidade.value = 'Itu'
      await p.salvarCadastro()
      assert.deepEqual(patches(calls).at(-1).body, { tipo_id: 't2', nome: '.sp', confirmar: false })
    }
  }
  // M-106: linha cadastrada depois com valor novo: entra no filtro já marcado
  {
    let lista = CADS
    const { p } = await pagina({
      aba: 'tag-envio',
      respostas: { 'GET /api/produto-cadastros': () => Promise.resolve({ tipos: TIPOS, cadastros: lista, centros_custo: CENTROS }) },
    })
    p.alternarFiltro('nome', '.sp', false)
    lista = [...CADS, cad('c9', 't2', 'Tag de envio', 'tag_envio', '.am')]
    await p.load()
    assert.ok(p.opcoesFiltro.value.nome.includes('.am'))
    assert.equal(p.marcado('nome', '.am'), true)
    assert.equal(p.marcado('nome', '.sp'), false, 'o que estava desmarcado continua')
    assert.deepEqual(p.cadastrosVisiveis.value.map((c) => c.id), ['c9', 'c4'])
  }
  console.log('cadastro-produtos-sfc: ok')
})().catch((e) => { console.error(e); process.exit(1) })
