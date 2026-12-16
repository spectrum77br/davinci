// node tests/pricing-gerente-m717.cjs — M-717 (10/12/2026, Prévia 132; pedido do dono: "troque o nome
// tarefas por Gerente, as sub abas continuam com o nome tarefas e resumos"). Na Vendas, a 1ª fileira
// fica Celular | Eletro | Mala | Faturamento | Gerente (desde a M-797, 11/12/2026: Gerente | Celular | Eletro |
// Faturamento | Mala — pricing-abas-sem-simbolo-m395.cjs). Só o texto do botão de cima muda: o
// data-botao-tarefas, o clique (Tarefas, ou Resumo para quem só vê o Resumo), a permissão, as rotas
// /pricing/tarefas e /pricing/resumo e as sub-abas Tarefas | Resumo ficam como eram.
// M-823 (Eduardo 12/12/2026): o Gerente é só do administrador — saiu a caixinha "Vendas — Tarefas"
// (tabela_precos_tarefas); verTarefas e verResumo = tabela_precos E administrador; + a sub-aba Chamados
// (/pricing/chamados, os chamados de origem Margem e Vendas).
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { parse } = require('vue/compiler-sfc')

const filename = path.resolve(__dirname, '../pages/pricing/[tab].vue')
const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
assert.deepEqual(errors, [])
const tpl = descriptor.template.content.replace(/<!--[\s\S]*?-->/g, '')
const setup = descriptor.scriptSetup.content

// O botão de cima: o mesmo de antes, com o texto novo.
const botao = /<button\b([^>]*\bdata-botao-tarefas\b[^>]*)>([\s\S]*?)<\/button>/.exec(tpl)
assert.ok(botao, 'o botão de cima (data-botao-tarefas) continua')
assert.equal(botao[2].trim(), 'Gerente', 'o texto do botão de cima é "Gerente"')
assert.match(botao[1], /v-if="verTarefas \|\| verResumo"/, 'a mesma conta de antes (M-823: só o administrador)')
assert.match(botao[1], /@click="setTab\(verTarefas \? 'tarefas' : 'resumo'\)"/, 'o mesmo clique de antes')
assert.match(botao[1], /:class="naAreaTarefas \? 'aba-ativa' : ''"/, 'acende nas duas sub-abas, como antes')
assert.equal((tpl.match(/>\s*Gerente\s*</g) || []).length, 1, '"Gerente" só no botão de cima')

// As sub-abas continuam "Tarefas" e "Resumo", nos mesmos botões. M-823: + "Chamados" depois do Resumo.
const i = tpl.indexOf('data-subabas-tarefas')
assert.ok(i > 0, 'as sub-abas continuam')
const sub = tpl.slice(i, tpl.indexOf('</div>', i))
const nomes = [...sub.matchAll(/<button\b[^>]*>([\s\S]*?)<\/button>/g)].map((m) => m[1].trim())
assert.deepEqual(nomes, ['Tarefas', 'Resumo', 'Chamados'], 'sub-abas Tarefas | Resumo | Chamados')
assert.match(sub, /data-subaba-tarefas/)
assert.match(sub, /data-botao-resumo/)
assert.match(sub, /v-if="verChamados"[\s\S]*data-subaba-chamados\s*@click="setTab\('chamados'\)"/)

// Rotas não mudam (M-823: + /pricing/chamados). M-823 (Eduardo 12/12/2026): o Gerente é só do administrador — a
// caixinha tabela_precos_tarefas não é mais lida; quem vê é a Tabela de Preços E o administrador (lib/gerentes.ts).
assert.match(setup, /^type Tab = 'tabela' \| 'contas' \| 'conferencia' \| 'tarefas' \| 'resumo' \| 'chamados' \| 'faturamento' \| 'comissao'$/m)
assert.doesNotMatch(setup, /useCan\('tabela_precos_tarefas'/)
assert.doesNotMatch(setup, /\bpodeTarefas\b/)
assert.match(setup, /const verTarefas = computed\(\(\) => podePrecos\.value && podeVerTarefas\(auth\.user, 'vendas'\)\)/)
assert.match(setup, /const verResumo = computed\(\(\) => podePrecos\.value && podeVerResumo\(auth\.user, 'vendas'\)\)/)
assert.match(setup, /const verChamados = computed\(\(\) => \(verTarefas\.value \|\| verResumo\.value\) && temChamados\('vendas'\)\)/)
assert.match(setup, /if \(t === 'tarefas' && verTarefas\.value\) return 'tarefas'/)
assert.match(setup, /if \(t === 'resumo' && verResumo\.value\) return 'resumo'/)
assert.match(setup, /if \(t === 'chamados' && verChamados\.value\) return 'chamados'/)
assert.match(setup, /router\.push\(\{ path: `\/pricing\/\$\{t\}`/)

console.log('ok: pricing-gerente-m717')
