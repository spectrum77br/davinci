// Run from apps/web: node tests/importacao-titulo-limpo.cjs
// M-279 (02/12/2026): a Descrição da Importação é o nome do produto no Estoque (nome_estoque) pela regra
// do Estoque — tituloLimpo, de apps/api/app/erp_local/static/product-title.js —, copiada para
// apps/web/lib/tituloLimpo.ts. Aqui:
//  1. os casos de teste da regra que estão no ui.cjs (apps/api/erp_local_tests/ui.cjs: "Título limpo: the
//     rule…", "Título limpo: with a dash in the main part…" e "Modelo da mala: the title rule…"), copiados
//     como estão, rodando na cópia da lib (em vez do tituloLimpo da página do ERP);
//  2. a cópia dá o MESMO resultado que o original em todos esses títulos e em mais um punhado (com e sem
//     cor, condições e dados da China): mudou um, o teste pede mudar o outro;
//  3. o uso da Importação: tituloLimpo(nome_estoque, cor, [], china) — sem a cor e sem o trecho do
//     fabricante (os dois EXEMPLOS do pedido).
//  4. M-515 (06/12/2026): a regra da mala (5º argumento, `produto`), com os casos do pedido que valem nas
//     3 cópias (apps/api/erp_local_tests/titulo_mala_casos.json, os mesmos do test_estoque_movimentacao.py
//     e do ui.cjs) e a igualdade das cópias também com o 5º argumento.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')

const fonteLib = fs.readFileSync(path.join(__dirname, '..', 'lib', 'tituloLimpo.ts'), 'utf8')
assert.ok(!/^import /m.test(fonteLib), 'lib sem import (o teste roda ela solta)')
const L = {}
new Function('exports', 'require', ts.transpileModule(fonteLib, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText)(L, () => { throw new Error('lib/tituloLimpo.ts não pode importar nada') })
const tituloLimpo = L.tituloLimpo
// O original, o do Estoque (script solto do ERP: as funções ficam no escopo do arquivo).
const original = new Function(`${fs.readFileSync(path.join(__dirname, '../../api/app/erp_local/static/product-title.js'), 'utf8')}\nreturn tituloLimpo`)()

const testes = []
const test = (nome, fn) => testes.push([nome, fn])

// ─── copiado do ui.cjs (dados e os três testes da regra) ────────────────────────────────────────────
// Título limpo (30/11/2026): a Descrição sem a cor e sem AVULSO/SALVADO quando a Cor e a Condição do
// produto já guardam isso (product-title.js). O nome no ERP e no Bling não muda: é só como a tela
// escreve. Os títulos são os reais de hoje; a Cor e as Condições vêm de um DaVinci de mentira (POST
// /api/produto-regras/lista), por código. [código, título no Bling, Cor do campo, Condições, Descrição].
const tlMala='Mala Lisa M2 tamanho 20 - Cinza Escuro (DT - DTLG014 - DT14) AVULSO SALVADO';
const tlLote='Lote ABS zABS-03 - 2 Mala 28 + 2 Mala 24 + 1 Frasqueira 12 AVULSO SALVADO';
const tlBobina='Bobina Stretch 50cmx0,25 micras - 3kg';
const tlCasos=[
 ['dg115.sp+a004.sp','Uranyx A17 Pro Max 12.128 - Vermelho + Relogio','Vermelho',['Novo'],'Uranyx A17 Pro Max 12.128 + Relogio'],
 ['z3001',tlMala,'Cinza Escuro',['Avulso','Salvado'],'Mala Lisa M2 tamanho 20 (DT - DTLG014 - DT14)'],
 ['z3002','Uranyx C2 4+256 Roxo AVULSO','Roxo',['Avulso'],'Uranyx C2 4+256'],
 ['z3003','Uranyx F105 12.64 - Preto + cartão 64GB AVULSO SALVADO AVULSO SALVADO','Preto',['Avulso','Salvado'],'Uranyx F105 12.64 + cartão 64GB'],
 ['z3004','Fone Uranyx UFB10 - Branco AVULSO','Branco',['Avulso'],'Fone Uranyx UFB10'],
 ['zabs-03',tlLote,'',['Avulso','Salvado'],'Lote ABS zABS-03 - 2 Mala 28 + 2 Mala 24 + 1 Frasqueira 12'],
 ['dg120.sp','Uranyx A18 Pro Max - S5 Edition 16.128 - Laranja','Laranja',[],'Uranyx A18 Pro Max - S5 Edition 16.128'],
 ['b019.12.24','Kit Malas Listrada M1 tamanho 12.24 Polegadas - Branca','Branco',[],'Kit Malas Listrada M1 tamanho 12.24 Polegadas'],
 ['b050.24','Mala Sinal P8 tamanho 24 - Preto (OM - PPB012 - Black - Premium - Extensiva / Roda Removivel)','Preto',[],'Mala Sinal P8 tamanho 24 (OM - PPB012 - Black - Premium - Extensiva / Roda Removivel)'],
 ['z3005','leite em po danone neoforte 400g AVULSO','',['Avulso'],'leite em po danone neoforte 400g'],
 ['i001',tlBobina,'',[],tlBobina],
];
// O que NÃO pode sair: campo Cor vazio, outra cor no campo (o AVULSO sai sempre, M-462); e o que o campo guarda
// sem o título dizer (o selo e a busca valem do mesmo jeito). `null` na Cor = o DaVinci não respondeu
// por esse produto (ignorado).
const tlOutros=[
 ['dg116.sp','Uranyx A17 Pro Max 12.128 - Vermelho','',[],'Uranyx A17 Pro Max 12.128 - Vermelho'],
 ['dg117.sp','Uranyx A17 Pro Max 12.128 - Azul','Azul Escuro',[],'Uranyx A17 Pro Max 12.128 - Azul'],
 ['z3006','Uranyx C2 16.128 - Dourado AVULSO','Dourado',['Novo'],'Uranyx C2 16.128'],
 ['z3007','Capa lisa','Preto',['Avulso'],'Capa lisa'],
 ['z3008','Película de vidro','Azul Índigo',['Salvado'],'Película de vidro'],
 ['x.semresp','Sem resposta - Preto AVULSO',null,[],'Sem resposta - Preto'],
];
const tlTodos=[...tlCasos,...tlOutros];

test('Título limpo: the rule — only what the Cor and the Condição already keep leaves the title, on the real titles of today',async()=>{
 const limpo=tituloLimpo;
 const lido=(nome,cor,condicoes)=>{const r=limpo(nome,cor,condicoes);return [r.texto,r.tirouCor,r.tirouCondicao];};
 for(const [,nome,cor,condicoes,esperado] of tlTodos.filter(c=>c[2]!==null))assert.equal(limpo(nome,cor,condicoes).texto,esperado,nome);
 const a17='Uranyx A17 Pro Max 12.128 - Vermelho + Relogio';
 assert.deepEqual(lido(a17,'Vermelho',[]),['Uranyx A17 Pro Max 12.128 + Relogio',true,false],'a cor sai; o acessório do kit (depois do " + ") fica');
 assert.deepEqual(lido(tlMala,'Cinza Escuro',['Avulso','Salvado']),['Mala Lisa M2 tamanho 20 (DT - DTLG014 - DT14)',true,true],'o parêntese do fornecedor fica no fim');
 assert.deepEqual(lido('leite em po danone neoforte 400g AVULSO','',['Avulso']),['leite em po danone neoforte 400g',false,true]);
 // Campo Cor vazio ou com OUTRA cor: a cor do título fica (a tela nunca esconde o que o campo não guarda).
 for(const cor of ['',null,undefined,'Azul','Vermelho Escuro'])assert.deepEqual(lido(a17,cor,[]),[a17,false,false],`Cor = ${cor}`);
 assert.equal(limpo('Mala X - Azul Escuro','Azul',[]).texto,'Mala X - Azul Escuro');
 assert.equal(limpo('Mala X - Azul','Azul Escuro',[]).texto,'Mala X - Azul');
 assert.equal(limpo('Mala X - Prata','Preto',[]).texto,'Mala X - Prata');
 // Apelidos da cor (01/12/2026, pedido do dono): "Tiffany" com a Cor "Azul Tiffany" e "Bordo"/"Bordô" com
 // a Cor "Burgundy" saem (títulos reais de b019, b054, b038 e z0378); só nesse sentido e só esses pares.
 assert.deepEqual(lido('Mala Listrada M1 tamanho 12 - Tiffany (DT - DTLG056 - DT32)','Azul Tiffany',[]),['Mala Listrada M1 tamanho 12 (DT - DTLG056 - DT32)',true,false],'"Tiffany" é apelido de "Azul Tiffany"');
 assert.equal(limpo('Kit Malas Listrada M1 tamanho 8.12.20.24 Polegadas - Tiffany + Acessórios','Azul Tiffany',[]).texto,'Kit Malas Listrada M1 tamanho 8.12.20.24 Polegadas + Acessórios');
 assert.equal(limpo('Mala Sorriso M6 tamanho 20 - Bordo (DT - DTLG115 - DT33)','Burgundy',[]).texto,'Mala Sorriso M6 tamanho 20 (DT - DTLG115 - DT33)');
 assert.equal(limpo('Mala Sorriso M6 tamanho 20 - Bordo (DT - DTLG115 - DT33) AVULSO SALVADO','Burgundy',['Salvado']).texto,'Mala Sorriso M6 tamanho 20 (DT - DTLG115 - DT33)','z0378');
 assert.equal(limpo('Kit 6 Malas Sorriso M6 - Bordô','Burgundy',[]).texto,'Kit 6 Malas Sorriso M6','com acento');
 assert.equal(limpo('Mala Chanfrada M3 tamanho 18 - BORDO','burgundy',[]).texto,'Mala Chanfrada M3 tamanho 18','maiúsculas');
 assert.equal(limpo('Mala Chanfrada M3 Bordo + Frasqueira','Burgundy',[]).texto,'Mala Chanfrada M3 + Frasqueira','apelido como última palavra');
 assert.equal(limpo('Mala Listrada M1 Tiffany','Azul Tiffany',[]).texto,'Mala Listrada M1','apelido como última palavra');
 assert.equal(limpo('Mala Sorriso M6 tamanho 20 - Burgundy','Burgundy',[]).texto,'Mala Sorriso M6 tamanho 20','o nome do campo continua valendo');
 // O que continua no título: outra cor, o apelido com outra Cor no campo, campo vazio, o sentido contrário.
 assert.equal(limpo('Kit Malas Mista M5 tamanho 8.18 Polegadas - Verde Tiffany','Azul Tiffany',[]).texto,'Kit Malas Mista M5 tamanho 8.18 Polegadas - Verde Tiffany','"Verde Tiffany" não é "Azul Tiffany"');
 assert.equal(limpo('Mala X - Tiffany','Verde Tiffany',[]).texto,'Mala X - Tiffany','o apelido é só da Azul Tiffany');
 assert.equal(limpo('Mala X - Bordo','Vinho',[]).texto,'Mala X - Bordo');
 assert.equal(limpo('Mala X - Bordo','',[]).texto,'Mala X - Bordo');
 assert.equal(limpo('Mala X - Azul Tiffany','Tiffany',[]).texto,'Mala X - Azul Tiffany','o sentido contrário não vale');
 assert.equal(limpo('Mala X - Burgundy','Bordo',[]).texto,'Mala X - Burgundy','o sentido contrário não vale');
 assert.equal(limpo('Mala X - Bordo Tiffany','Burgundy',[]).texto,'Mala X - Bordo Tiffany','depois do traço é o texto inteiro');
 // M-462 (04/12/2026): o AVULSO sai sempre, com qualquer condição ou nenhuma; o SALVADO só com Salvado marcado.
 for(const condicoes of [[],['Novo'],['Salvado'],null])assert.deepEqual(lido('Uranyx C2 4+256 Roxo AVULSO','Roxo',condicoes),['Uranyx C2 4+256',true,true],`dg1000.pi, ${condicoes}`);
 assert.deepEqual(lido('Fone Uranyx UFB10 - Branco AVULSO','',['Novo']),['Fone Uranyx UFB10 - Branco',false,true]);
 assert.deepEqual(lido('Uranyx P1 4+256 Branco AVULSO AVULSO','Branco',['Novo']),['Uranyx P1 4+256',true,true],'z2830: repetido também');
 assert.deepEqual(lido(tlMala,'',[]),['Mala Lisa M2 tamanho 20 - Cinza Escuro (DT - DTLG014 - DT14) SALVADO',false,true]);
 assert.deepEqual(lido(tlMala,'',['Salvado']),['Mala Lisa M2 tamanho 20 - Cinza Escuro (DT - DTLG014 - DT14)',false,true]);
 assert.deepEqual(lido('Uranyx F110L 8.128 - Preto AVULSO SALVADO','Preto',['Salvado']),['Uranyx F110L 8.128',true,true],'z2819 com só Salvado: como na prévia');
 assert.deepEqual(lido('Uranyx F105 12.64 - Preto + cartão 64GB AVULSO SALVADO AVULSO SALVADO','Preto',['Salvado']),['Uranyx F105 12.64 + cartão 64GB',true,true],'z2814: as palavras repetidas também');
 assert.deepEqual(lido(tlLote,'',['Salvado']),['Lote ABS zABS-03 - 2 Mala 28 + 2 Mala 24 + 1 Frasqueira 12',false,true]);
 assert.deepEqual(lido('Mala X - Preto AVULSO (DT - 1) SALVADO','Preto',['Salvado']),['Mala X (DT - 1)',true,true],'o AVULSO antes do parêntese também');
 assert.deepEqual(lido('Mala Sinal P8 tamanho 24 - Preto AVARIADO','Preto',['Salvado']),['Mala Sinal P8 tamanho 24',true,true],'AVARIADO é do Salvado');
 assert.deepEqual(lido('Mala Sinal P8 tamanho 24 - Preto AVARIADO','Preto',['Avulso']),['Mala Sinal P8 tamanho 24 AVARIADO',true,false]);
 assert.deepEqual(lido('Mala X - Preto AVULSO (DT - 1)','Preto',['Avulso']),['Mala X (DT - 1)',true,true],'a palavra antes do parêntese também sai');
 // O traço que não é cor: o lote só perde AVULSO SALVADO, com qualquer Cor no campo; a bobina, nada.
 assert.deepEqual(lido(tlLote,'Preto',['Avulso','Salvado']),['Lote ABS zABS-03 - 2 Mala 28 + 2 Mala 24 + 1 Frasqueira 12',false,true]);
 assert.deepEqual(lido(tlLote,'Preto',[]),['Lote ABS zABS-03 - 2 Mala 28 + 2 Mala 24 + 1 Frasqueira 12 SALVADO',false,true]);
 assert.deepEqual(lido(tlBobina,'Preto',['Avulso','Salvado']),[tlBobina,false,false]);
 // A mesma cor escrita de outro jeito: feminino, sem acento, maiúsculas — depois do traço ou no fim.
 for(const [titulo,campo] of [['Branca','Branco'],['Preta','Preto'],['Amarela','Amarelo'],['Vermelha','Vermelho'],['Roxa','Roxo'],['Dourada','Dourado'],['Cinza Escura','Cinza Escuro']]){
  assert.equal(limpo(`Mala Lisa M2 tamanho 20 - ${titulo}`,campo,[]).texto,'Mala Lisa M2 tamanho 20',titulo);
  assert.equal(limpo(`Mala Lisa M2 ${titulo} + Frasqueira`,campo,[]).texto,'Mala Lisa M2 + Frasqueira',`${titulo} como última palavra`);
 }
 assert.equal(limpo('Kit 6 Malas Mista M5  - Azul Petroleo','Azul Petróleo',[]).texto,'Kit 6 Malas Mista M5');
 assert.equal(limpo('Mala X - PRETO','preto',[]).texto,'Mala X');
 // Nada tirado = o nome igualzinho (até os dois espaços); e a regra nunca deixa a Descrição vazia.
 for(const [nome,cor,condicoes] of [['Kit 6 Malas Lisa M2  - Preto','',[]],['Kit 6 Malas Lisa M2  - Preto','Azul',['Avulso']],['Caixa 390x280x565 ONDA C REF 20  (nova)','Preto',['Avulso','Salvado']],['Preto','Preto',[]],['AVULSO','',['Avulso']],['','Preto',['Avulso']]])
  assert.deepEqual(lido(nome,cor,condicoes),[nome,false,false],JSON.stringify(nome));
 assert.equal(limpo(null,'Preto',['Avulso']).texto,'');
});


// Revisão de 30/11, achado 3: com " - " na parte principal, a cor só pode ser o texto depois do ÚLTIMO
// traço; a regra da última palavra vale só para o título sem traço. Antes, "Relógio Y - Preto Dourado"
// com Cor = Dourado virava "Relógio Y - Preto" (a tela e o Excel passavam a dizer outra cor).
// [código, título no Bling, Cor do campo, Condições, Descrição].
const tlDuasCores=[
 ['z3101','Relógio Y - Preto Dourado','Dourado',[],'Relógio Y - Preto Dourado'],
 ['z3102','Mala Xadrez - Preto e Branco','Branco',['Novo'],'Mala Xadrez - Preto e Branco'],
 ['z3103','Mala Xadrez - Preto e Branca + Frasqueira AVULSO','Branco',['Avulso'],'Mala Xadrez - Preto e Branca + Frasqueira'],
 ['z3104','Uranyx A18 Pro Max - S5 Edition 16.128 Laranja','Laranja',[],'Uranyx A18 Pro Max - S5 Edition 16.128 Laranja'],
];
test('Título limpo: with a dash in the main part only the text after the last dash can be the colour — a two-colour title loses nothing',async()=>{
 const limpo=tituloLimpo;
 const lido=(nome,cor,condicoes)=>{const r=limpo(nome,cor,condicoes);return [r.texto,r.tirouCor,r.tirouCondicao];};
 assert.deepEqual(lido('Relógio Y - Preto Dourado','Dourado',[]),['Relógio Y - Preto Dourado',false,false],'não vira "Relógio Y - Preto"');
 assert.deepEqual(lido('Mala Xadrez - Preto e Branco','Branco',[]),['Mala Xadrez - Preto e Branco',false,false],'não vira "Mala Xadrez - Preto e"');
 assert.deepEqual(lido('Mala Xadrez - Preto e Branca','Branco',[]),['Mala Xadrez - Preto e Branca',false,false],'o feminino também não');
 assert.deepEqual(lido('Mala X - Azul Cinza Escuro','Cinza Escuro',[]),['Mala X - Azul Cinza Escuro',false,false],'cor de duas palavras');
 for(const [,nome,cor,condicoes,esperado] of tlDuasCores)assert.equal(limpo(nome,cor,condicoes).texto,esperado,nome);
 // As condições marcadas continuam saindo, com a cor no lugar.
 assert.deepEqual(lido('Relógio Y - Preto Dourado (DT - 9) AVULSO SALVADO','Dourado',['Avulso','Salvado']),['Relógio Y - Preto Dourado (DT - 9)',false,true]);
 // O traço dizendo a cor do campo, inteira, continua saindo.
 assert.deepEqual(lido('Relógio Y - Preto Dourado','Preto Dourado',[]),['Relógio Y',true,false]);
 assert.deepEqual(lido('Uranyx A18 Pro Max - S5 Edition 16.128 - Laranja','Laranja',[]),['Uranyx A18 Pro Max - S5 Edition 16.128',true,false],'vale o último traço');
 // Sem " - " na parte principal a última palavra continua valendo: o traço sem espaços (o do código
 // "zABS-03") e o traço que só aparece depois do " + " não contam.
 assert.deepEqual(lido('Uranyx C2 4+256 Roxo AVULSO','Roxo',['Avulso']),['Uranyx C2 4+256',true,true]);
 assert.deepEqual(lido('Mala Lisa M2 Cinza Escuro + Frasqueira','Cinza Escuro',[]),['Mala Lisa M2 + Frasqueira',true,false]);
 assert.deepEqual(lido('Kit zABS-03 Preto','Preto',[]),['Kit zABS-03',true,false]);
 assert.deepEqual(lido('Uranyx C2 4+256 Roxo + Capa - Fumê','Roxo',[]),['Uranyx C2 4+256 + Capa - Fumê',true,false]);
});

const mmLisa={modelo:'DT-LG014',cor:'DT17',fornecedor:'DT Luggage'},mmOnda={modelo:'ppb810',cor:'grey blue',fornecedor:'Omaska'};
const mmLosangulo={modelo:'DT-XS5426',cor:'DT14',fornecedor:'DT Luggage'},mmMochila={modelo:'mochila',cor:'bege',fornecedor:'Omaska'};
const mmNomeOnda='Mala Onda P7 tamanho 24 - Azul Claro (OM - PPB810 - Grey Blue - Premium - Extensiva / Roda Removivel)';
const mmNomeMe2='Mala dt Executivo ME2 tamanho 20 - Preto (LAP-DT2588 - Black - Trava Tripla) tamanho 20';
const mmCasos=[
 ['b002.18','Mala Lisa M2 tamanho 18 - Roxa (DT - DTLG014 - DT17)','Roxo','M2 Lisa','ABS',mmLisa,'Mala Lisa M2 tamanho 18'],
 // O kit nunca teve o parêntese no nome: herda os dados da China da mala dele.
 ['b002.12.18','Kit Malas Lisa M2 tamanho 12.18 Polegadas - Roxa','Roxo','M2 Lisa','ABS',mmLisa,'Kit Malas Lisa M2 tamanho 12.18 Polegadas'],
 ['b111.24',mmNomeOnda,'Azul Claro','P7 Onda','PP (expansor e roda removível)',mmOnda,'Mala Onda P7 tamanho 24 (Premium - Extensiva / Roda Removivel)'],
 // Antes da carga: sem Produto modelo ("—"). O título escreve o modelo sem a sigla (DT + XS5426).
 ['b039.20','Mala Losangulo M4 tamanho 20 - Cinza Escuro (DT - XS5426 - DT14)','Cinza Escuro',null,'ABS',mmLosangulo,'Mala Losangulo M4 tamanho 20'],
 // Dados da China sem modelo nenhum: "—".
 ['bp001','Mochila - Bege','Bege',null,null,mmMochila,'Mochila'],
 // Mala SEM dados da China na Importação: tudo como sempre (o parêntese fica).
 ['b117.20',mmNomeMe2,'Preto','ME2 Executivo','Executiva ME2',null,mmNomeMe2],
 // Só o fornecedor não é dado da China (o DaVinci nunca manda assim; a tela não depende disso): texto.
 ['b118.20','Mala Executivo ME1 tamanho 20 - Prata (OM - X1)','Prata','ME1 Executivo','Executiva ME1',{modelo:'',cor:null,fornecedor:'Omaska'},'Mala Executivo ME1 tamanho 20 (OM - X1)'],
 // Celular: sem Produto modelo; o Modelo do certificado é o USM003.
 ['dg115.ci','Uranyx A17 Pro Max 12.128 - Vermelho','Vermelho',null,'USM003',null,'Uranyx A17 Pro Max 12.128'],
 ['a075','Chaveiro Poofy','',null,null,null,'Chaveiro Poofy'],
 ['x.semresp','Mala Lisa M2 tamanho 24 - Prata (DT - DTLG014 - DT13)',null,null,null,null,'Mala Lisa M2 tamanho 24 - Prata (DT - DTLG014 - DT13)'],
];
const mmTemChina=china=>!!(china&&(china.modelo||china.cor)),mmComChina=mmCasos.filter(c=>mmTemChina(c[5])).map(c=>c[0]);

test('Modelo da mala: the title rule — only what the China fields already keep leaves the supplier parenthesis; without them nothing changes',async()=>{
 const limpo=tituloLimpo;
 const lido=(nome,cor,condicoes,china)=>{const r=limpo(nome,cor,condicoes,china);return [r.texto,r.tirouCor,r.tirouCondicao,r.tirouChina];};
 const lisa='Mala Lisa M2 tamanho 18 - Roxa (DT - DTLG014 - DT17)';
 for(const [,nome,cor,,,china,esperado] of mmCasos.filter(c=>c[2]!==null))assert.equal(limpo(nome,cor,[],china).texto,esperado,nome);
 assert.deepEqual(lido(lisa,'Roxo',[],mmLisa),['Mala Lisa M2 tamanho 18',true,false,true]);
 assert.deepEqual(lido(lisa,'',[],mmLisa),['Mala Lisa M2 tamanho 18 - Roxa',false,false,true],'só o parêntese: a cor do título fica sem o campo Cor');
 // Sem o 4º argumento (quem já chamava) e sem modelo nem cor nele: igualzinho a antes.
 assert.deepEqual(lido(lisa,'Roxo',[]),['Mala Lisa M2 tamanho 18 (DT - DTLG014 - DT17)',true,false,false]);
 for(const china of [undefined,null,'',{},'DT-LG014',{fornecedor:'DT Luggage'},{modelo:' ',cor:null,fornecedor:'DT Luggage'}]){
  assert.deepEqual(lido(lisa,'Roxo',[],china),lido(lisa,'Roxo',[]),JSON.stringify(china));
  assert.deepEqual(lido(lisa,'',[],china),[lisa,false,false,false],JSON.stringify(china));
 }
 // A comparação: sem maiúsculas, espaços e hífens — nunca um pedaço.
 for(const [paren,china] of [['(DT - DTLG014 - DT17)',{modelo:'dt-lg014',cor:'dt 17',fornecedor:'dtluggage'}],['(DT - PPDT804 - DT02)',{modelo:'PP-DT804',cor:'DT02',fornecedor:'DT Luggage'}],['(OM - PPB088 - Grey Blue)',{modelo:'PPB088',cor:'grey blue',fornecedor:'omaska'}],['(OM - ALOB2058 - Black)',{modelo:'AL OB2058',cor:'black',fornecedor:'Omaska'}],['(DT - XS5426 - DT14)',mmLosangulo]])
  assert.equal(limpo(`Mala X tamanho 20 - Preto ${paren}`,'',[],china).texto,'Mala X tamanho 20 - Preto',paren);
 assert.equal(limpo('Mala Seta P5 tamanho 16 - Champanhe (OM - PPB088 - Champagn)','Champanhe',[],{modelo:'PPB088',cor:'champagne',fornecedor:'Omaska'}).texto,'Mala Seta P5 tamanho 16 (Champagn)','"Champagn" não é o campo inteiro: fica');
 assert.equal(limpo('Mala X (DT - DTLG01 - DT1)','',[],mmLisa).texto,'Mala X (DT - DTLG01 - DT1)','um pedaço do modelo ou da cor não é o campo');
 // Só sai a parte que o campo guarda; a sigla do fornecedor só no começo, com o nome dele começando por
 // ela, e só se o modelo ou a cor saiu.
 assert.equal(limpo(lisa,'',[],{modelo:'DT-LG056',cor:'DT17',fornecedor:'DT Luggage'}).texto,'Mala Lisa M2 tamanho 18 - Roxa (DTLG014)','outro modelo no campo: o do título fica');
 assert.equal(limpo(lisa,'',[],{modelo:'DT-LG014',cor:'DT02',fornecedor:'DT Luggage'}).texto,'Mala Lisa M2 tamanho 18 - Roxa (DT17)','outra cor no campo: a do título fica');
 assert.deepEqual(lido(lisa,'',[],{modelo:'DT-LG056',cor:'DT02',fornecedor:'DT Luggage'}),[lisa,false,false,false],'nem o modelo nem a cor: a sigla também fica');
 assert.equal(limpo(lisa,'',[],{...mmLisa,fornecedor:'Omaska'}).texto,'Mala Lisa M2 tamanho 18 - Roxa (DT)','DT não é o começo de Omaska');
 assert.equal(limpo(lisa,'',[],{modelo:'DT-LG014',cor:'DT17'}).texto,'Mala Lisa M2 tamanho 18 - Roxa (DT)','sem fornecedor no campo, a sigla fica');
 assert.equal(limpo('Mala X (DTLG014 - DT - DT17)','',[],mmLisa).texto,'Mala X (DT)','a sigla só sai quando é a primeira parte');
 assert.equal(limpo('Mala X (OM - XS5426 - DT14)','',[],{...mmLosangulo,fornecedor:'Omaska'}).texto,'Mala X (XS5426)','OM + XS5426 não é o modelo DT-XS5426');
 // O que sobra do parêntese fica nele; o que vem depois (AVULSO / SALVADO) segue a regra de sempre.
 assert.deepEqual(lido(mmNomeOnda,'Azul Claro',[],mmOnda),['Mala Onda P7 tamanho 24 (Premium - Extensiva / Roda Removivel)',true,false,true]);
 assert.equal(limpo('Mala Executivo ME1 tamanho 20 - Preto (DT - DTLG197E - DT02 - Duplo)','Preto',[],{modelo:'DT-LG197E',cor:'DT02',fornecedor:'DT Luggage'}).texto,'Mala Executivo ME1 tamanho 20 (Duplo)');
 const avulsa='Mala Lisa M2 tamanho 20 - Cinza Escuro (DT - DTLG014 - DT14) AVULSO SALVADO',china14={...mmLisa,cor:'DT14'};
 assert.deepEqual(lido(avulsa,'Cinza Escuro',['Avulso','Salvado'],china14),['Mala Lisa M2 tamanho 20',true,true,true]);
 assert.deepEqual(lido(avulsa,'',[],china14),['Mala Lisa M2 tamanho 20 - Cinza Escuro SALVADO',false,true,true]);
 assert.deepEqual(lido(avulsa,'',['Avulso'],china14),['Mala Lisa M2 tamanho 20 - Cinza Escuro SALVADO',false,true,true]);
 // Não é o parêntese do fornecedor, não está no fim ou não há parêntese: nada sai (nem os dois espaços).
 for(const nome of ['Caixa 360x230x470 ONDA C REF 18 (nova)',mmNomeMe2,'Kit 6 Malas Lisa M2  - Preto','Kit Malas Lisa M2 tamanho 12.18 Polegadas - Roxa','(DT - DTLG014 - DT17)',''])
  assert.deepEqual(lido(nome,'',[],mmLisa),[nome,false,false,false],JSON.stringify(nome));
});

// ─── a cópia é o original ───────────────────────────────────────────────────────────────────────────
// Todos os títulos acima, com as combinações de Cor, Condições e China deles e mais umas trocadas: a
// lib da tela e o product-title.js dão a MESMA resposta (texto e os três "tirou").
test('M-279: lib/tituloLimpo.ts dá o mesmo resultado que o product-title.js do Estoque', async () => {
  const nomes = [...tlTodos.map((c) => c[1]), ...tlDuasCores.map((c) => c[1]), ...mmCasos.map((c) => c[1]),
    tlMala, tlLote, tlBobina, mmNomeOnda, mmNomeMe2, 'Uranyx A17 Pro Max 12.128 - Laranja', 'Mala Arco P2 tamanho 14 - Azul Escuro (DT - PPDT804 - DT02)',
    'Kit 6 Malas Lisa M2  - Preto', 'Mala Sorriso M6 tamanho 20 - Bordô (DT - DTLG115 - DT33) AVULSO SALVADO', '', null, undefined]
  const cores = ['', null, 'Preto', 'Roxo', 'Laranja', 'Azul Escuro', 'Cinza Escuro', 'Branco', 'Burgundy', 'Azul Tiffany', 'Dourado',
    ...new Set([...tlTodos, ...tlDuasCores, ...mmCasos].map((c) => c[2]).filter((c) => typeof c === 'string'))]
  const condicoes = [[], ['Novo'], ['Avulso'], ['Salvado'], ['Avulso', 'Salvado'], null]
  const chinas = [undefined, null, {}, mmLisa, mmOnda, mmLosangulo, mmMochila, { modelo: 'PP-DT804', cor: 'DT02', fornecedor: 'DT Luggage' },
    { ...mmLisa, fornecedor: 'Omaska' }, { modelo: '', cor: null, fornecedor: 'Omaska' }, ...mmCasos.map((c) => c[5])]
  let n = 0
  for (const nome of nomes) for (const cor of cores) for (const cond of condicoes) for (const china of chinas) {
    assert.deepEqual({ ...tituloLimpo(nome, cor, cond, china) }, { ...original(nome, cor, cond, china) }, JSON.stringify([nome, cor, cond, china]))
    n++
  }
  assert.ok(n > 10000, `${n} combinações`)
  // Sem o 4º argumento também (quem chama com 3).
  for (const [, nome, cor, cond] of [...tlTodos, ...tlDuasCores]) assert.deepEqual({ ...tituloLimpo(nome, cor, cond) }, { ...original(nome, cor, cond) })
})

// ─── M-515: a regra da mala ─────────────────────────────────────────────────────────────────────────
const casosMala = JSON.parse(fs.readFileSync(path.join(__dirname, '../../api/erp_local_tests/titulo_mala_casos.json'), 'utf8'))
test('M-515: os casos do pedido (só no Centro de custo Mala; Celular, Eletro e sem centro como hoje) — na cópia da lib e no original', async () => {
  assert.ok(casosMala.length >= 20)
  for (const c of casosMala) {
    for (const [qual, f] of [['lib', tituloLimpo], ['product-title.js', original]]) {
      const r = f(c.nome, c.cor, c.condicoes, c.china, c.produto)
      assert.equal(r.texto, c.esperado, `${qual}: ${c.codigo}`)
      assert.equal(r.tirouMala, c.esperado !== c.hoje, `${qual}: ${c.codigo} (tirouMala)`)
      assert.equal(f(c.nome, c.cor, c.condicoes, c.china).texto, c.hoje, `${qual}: ${c.codigo} sem o 5º argumento = hoje`)
    }
  }
  // Os passos, um por um.
  const mala = (modelo, composto = false) => ({ modelo, centro: 'Mala', composto })
  const limpo = (nome, produto, cor = '') => tituloLimpo(nome, cor, [], null, produto).texto
  assert.equal(limpo('Mala Arco P2 tamanho 14', mala('P2 Arco')), 'Mala tamanho 14', 'nas duas ordens')
  assert.equal(limpo('Mala ARCO p2 tamanho 14', mala('P2 Arco')), 'Mala tamanho 14', 'sem diferença de maiúscula')
  assert.equal(limpo('Mala Losângulo M4 tamanho 14', mala('M4 Losangulo')), 'Mala tamanho 14', 'nem de acento')
  assert.equal(limpo('Mala Arcos P22 tamanho 14', mala('P2 Arco')), 'Mala Arcos P22 tamanho 14', 'palavra inteira')
  assert.equal(limpo('Mala Arco P2 tamanho 14', mala(null)), 'Mala Arco P2 tamanho 14', 'sem Produto modelo: o passo 1 não tira nada')
  assert.equal(limpo('Mala X (DT - P2 - Arco) tamanho 8', mala('P2 Arco')), 'Mala X tamanho 8', 'o parêntese sai inteiro')
  assert.equal(limpo('Mala X (Premium - Trava Tripla - Duplo - Trava Dupla - Extensiva)', mala(null)), 'Mala X (Premium - Trava Tripla - Duplo - Trava Dupla)', 'só as características ficam')
  assert.equal(limpo('Mala X (PREMIUM)', mala(null)), 'Mala X (PREMIUM)', 'como estão escritas')
  assert.equal(limpo('Mala dt X tamanho 8 (DT - DTLG014 - DT17)', mala(null)), 'Mala X tamanho 8', 'o "dt" solto sai; o DT do parêntese sai com o parêntese')
  assert.equal(limpo('Mala X tamanho 20 (Duplo) tamanho 24', mala(null)), 'Mala X tamanho 20 (Duplo) tamanho 24', 'só o tamanho REPETIDO sai do fim')
  assert.equal(limpo('Mala tamanho 14.24', mala(null, true)), 'Kit Malas tamanho 14.24', 'kit: Mala vira Kit Malas')
  assert.equal(limpo('Mala tamanho 14.24', mala(null, false)), 'Mala tamanho 14.24', 'simples: não')
  assert.equal(limpo('Mala tamanho 20 + Acessórios', mala(null, true)), 'Mala tamanho 20 + Acessórios', 'kit sem número com ponto: não')
  assert.equal(limpo('Kit Malas Arco P2 tamanho 14.20 Polegadas + Acessórios', mala('P2 Arco', true)), 'Kit Malas tamanho 14.20 Polegadas + Acessórios', 'Polegadas e + Acessórios ficam')
  // Outro centro (ou nenhum, ou o 5º argumento inválido): igualzinho a hoje.
  for (const produto of [undefined, null, '', 'Mala', {}, { modelo: 'P2 Arco' }, { modelo: 'P2 Arco', centro: 'Celular' }, { modelo: 'P2 Arco', centro: 'Malas' }, { modelo: 'P2 Arco', centro: '—' }]) {
    const nome = 'Mala dt Arco P2 tamanho 14 - Roxo (DT - PPDT804 - DT07) tamanho 14'
    assert.deepEqual({ ...tituloLimpo(nome, 'Roxo', [], null, produto) }, { ...tituloLimpo(nome, 'Roxo', [], null), tirouMala: false }, JSON.stringify(produto))
  }
})

test('M-515: lib/tituloLimpo.ts dá o mesmo resultado que o product-title.js também com o 5º argumento', async () => {
  const nomes = [...casosMala.map((c) => c.nome), ...mmCasos.map((c) => c[1]), tlMala, tlLote, mmNomeOnda, mmNomeMe2,
    'Mala dt tamanho 20 tamanho 20', 'Mala Lisa M2 tamanho 20 (Premium) tamanho 24', 'Mala (DT - X1 - Y) Arco P2 (Duplo) + Frasqueira',
    'Mala Arco P2 tamanho 14 - Azul (sem fim', 'Mala ( Premium ) tamanho 8', 'mala tamanho 8.12 Polegadas', 'dt', '  dt  Mala  ',
    'Mala dt\tExecutivo\u00a0ME2 tamanho 20  tamanho 20 ', '', null]
  const cores = ['', null, 'Preto', 'Roxo Escuro', 'Champanhe']
  const condicoes = [[], ['Salvado']]
  const chinas = [null, mmLisa, { modelo: 'PP-DT804', cor: 'DT07', fornecedor: 'DT Luggage' }, { modelo: 'PPB012', cor: 'Black', fornecedor: 'Omaska' }]
  const produtos = [undefined, null, {}, ...new Map(casosMala.map((c) => [JSON.stringify(c.produto), c.produto])).values(),
    { modelo: 'Losangulo M4', centro: ' Mála ' }, { modelo: 'dt Premium', centro: 'Mala' }]
  let n = 0
  for (const nome of nomes) for (const cor of cores) for (const cond of condicoes) for (const china of chinas) for (const produto of produtos) {
    assert.deepEqual({ ...tituloLimpo(nome, cor, cond, china, produto) }, { ...original(nome, cor, cond, china, produto) }, JSON.stringify([nome, cor, cond, china, produto]))
    n++
  }
  assert.ok(n > 10000, `${n} combinações`)
})

// ─── o uso da Importação ────────────────────────────────────────────────────────────────────────────
// Descrição = tituloLimpo(nome_estoque, cor, [], china).texto: sem a cor e sem o trecho do fabricante.
test('M-279: a Descrição da Importação — os EXEMPLOS do pedido', async () => {
  const descricao = (nome, cor, china) => tituloLimpo(nome, cor, [], china).texto
  assert.equal(descricao('Uranyx A17 Pro Max 12.128 - Laranja', 'Laranja', null), 'Uranyx A17 Pro Max 12.128')
  assert.equal(descricao('Mala Arco P2 tamanho 14 - Azul Escuro (DT - PPDT804 - DT02)', 'Azul Escuro', { modelo: 'PP-DT804', cor: 'DT02', fornecedor: 'DT Luggage' }), 'Mala Arco P2 tamanho 14')
  // Só a cor do campo e só o que a China guarda: o resto do nome fica.
  assert.equal(descricao('Mala Arco P2 tamanho 14 - Azul Escuro (DT - PPDT804 - DT02)', '', null), 'Mala Arco P2 tamanho 14 - Azul Escuro (DT - PPDT804 - DT02)')
  assert.equal(descricao('Uranyx A17 Pro Max 12.128 - Laranja', 'Azul', null), 'Uranyx A17 Pro Max 12.128 - Laranja')
  assert.equal(descricao(null, 'Laranja', null), '')
})

;(async () => {
  for (const [nome, fn] of testes) {
    try {
      await fn()
    } catch (e) {
      console.error(`FALHOU: ${nome}`)
      console.error(e)
      process.exit(1)
    }
  }
  console.log(`importacao-titulo-limpo: ${testes.length} testes ok (casos do ui.cjs na cópia da lib + igual ao product-title.js)`)
})()
