// 11/12/2026 (dono, para o pessoal de vendas: "em estoque ... eles possam abrir"; "o pessoal de vendas podem
// alterar"): a PÁGINA DO PRODUTO da aba Produtos de consulta (product-consulta.js), com as telas de verdade do ERP
// (os arquivos na ordem do index.html) num navegador de mentira (jsdom), atrás do portão, como quem não é
// administrador. Nada sai daqui: o fetch dublê responde o /me, a lista (GET /api/estoque/consulta) e a rota nova
// (GET e PUT /api/estoque/consulta/produto) e guarda o que a tela pediu.
//   Ver    → clicar na Descrição abre a página só para olhar, com o Custo (R$) só para ler;
//   Editar → as caixas que o servidor lista em `campos` abrem e o Salvar manda SÓ o que mudou.
//   /opt/homebrew/bin/node erp_local_tests/consulta-produto.cjs
process.env.TZ='UTC';
const {test,afterEach}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {createRequire}=require('node:module');
const {randomUUID}=require('node:crypto');
const webRequire=createRequire(path.resolve(__dirname,'../../web/package.json'));
const {JSDOM}=webRequire('jsdom');
const assets=path.resolve(__dirname,'../app/erp_local/static');
const html=fs.readFileSync(path.join(assets,'index.html'),'utf8');
const scripts=[...html.matchAll(/<script src="\/assets\/([^"]+)"/g)].map(m=>m[1]);
const code=scripts.map(name=>fs.readFileSync(path.join(assets,name),'utf8')).join('\n');
const doms=new Set();
afterEach(()=>{for(const dom of doms)dom.window.close();doms.clear();});
const settle=async(n=10)=>{for(let i=0;i<n;i++)await new Promise(r=>setImmediate(r));};
const plain=v=>JSON.parse(JSON.stringify(v));

const AZUL='22222222-2222-4222-8222-222222222222',PRETO='11111111-1111-4111-8111-111111111111',A17='33333333-3333-4333-8333-333333333333';
const LISTA=[
 {sku:'a001.ci',kit:false,numero:'a001',tag_envio:'.ci',nome:'Fone A001 - Preto',descricao:'Fone A001',produto_modelo:'A001',cor:'Preto',condicao:'Novo',categoria:'Fones',disponivel:422,fotos:0,videos:0,linha:null},
 {sku:'a001.pi',kit:false,numero:'a001',tag_envio:'.pi',nome:'Fone A001 - Preto',descricao:'Fone A001',produto_modelo:'A001',cor:'Preto',condicao:null,categoria:'Fones',disponivel:5,fotos:0,videos:0,linha:null},
 {sku:'b009.pi',kit:false,numero:'b009',tag_envio:'.pi',nome:'Mala <b>B009</b>',descricao:'Mala <b>B009</b>',produto_modelo:null,cor:null,condicao:null,categoria:'Mala',disponivel:0,fotos:0,videos:0,linha:null},
];
// A resposta do servidor (services/estoque_consulta_produto._pagina): quem só vê recebe `campos` vazio e nenhuma opção.
const PAGINA={sku:'a001.ci',sku_base:'a001',kit:false,situacao:'Ativado',nome:'Fone A001 - Preto',versao:4,categoria:'Fones',centro_custo:'Celular',categoria_venda:'Acessórios',
 composicao:null,produto_modelo_fabricante:'TWS-1',custo:'630.5',medidas:{comprimento:'16.500',largura:'8.000',altura:null,peso:'0.250'},
 medidas_anuncio:{comprimento:17,largura:null,altura:null,peso:null},ean:'7891000315507',certificado:'Anatel 123',certificado_numero:'123',certificado_validade:'2027-01-31',
 modelo_certificado:'A001',garantia_meses:12,codigos:[{sku:'a001.ci',tag_envio:'.ci',disponivel:422},{sku:'a001.pi',tag_envio:'.pi',disponivel:5}],total:427,
 pode_editar:false,campos:[],cor_id:PRETO,cor:'Preto',produto_modelo_id:A17,produto_modelo:'A17',condicao:'Novo'};
const CAMPOS=['altura','comprimento','cor_id','ean','garantia_meses','largura','nome','peso','produto_modelo_id'];
const EDITAVEL={...PAGINA,pode_editar:true,campos:CAMPOS,opcoes:{cores:[{id:AZUL,nome:'Azul'},{id:PRETO,nome:'Preto'}],modelos:[{id:A17,nome:'A17'}]}};
const EU={id:'u-vendas',name:'israel',role:'user',status:'active',permissions:{estoque_produtos:{view:true}},stock_tags:['ci','pi'],erp:false,erp_movimentacao:false,erp_produtos:true,erp_produtos_editar:false};

async function abrirTela(me,{pagina=PAGINA}={}){
 const corpo=html.replace('<body>','<body data-erp-portao="1" class="embedded">');
 const dom=new JSDOM(corpo,{url:'http://127.0.0.1:8765/erp?embed=1#products',runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,d=w.document;
 const f={calls:[],pagina:plain(pagina),lista:plain(LISTA),getStatus:200,putStatus:200,putResposta:null,hold:null,pending:[]};
 f.handle=async(url,options={})=>{
  const u=new URL(url,'http://127.0.0.1:8765'),method=String(options.method||'GET').toUpperCase(),params=Object.fromEntries(u.searchParams);
  const body=options.body?JSON.parse(options.body):null;
  f.calls.push({path:u.pathname,params,method,body,credentials:options.credentials});
  const reply=(status,data)=>({ok:status<400,status,json:async()=>plain(data)});
  let r;
  if(u.pathname==='/api/auth/me')r=reply(200,me);
  else if(u.pathname==='/api/estoque/consulta')r=reply(200,{data:f.lista,tags_envio:['.ci','.pi']});
  // 17/12/2026: o botão Manutenção (POST /api/pedidos-venda/manutencao/do-estoque); f.man = [status, resposta] em fila.
  else if(u.pathname==='/api/pedidos-venda/manutencao/do-estoque'&&method==='POST'){
   f.manChaves=(f.manChaves||[]).concat(options.headers?.['Idempotency-Key']);
   const [st,data]=(f.man||[]).shift()||[200,{id:'m1',sku:body.sku,quantidade:body.quantidade,estado:'ok',texto:`${body.sku} saiu do estoque e está em Pedidos › Manutenção.`}];
   if(st===0)throw new TypeError('rede');
   if(st===200){const c=f.pagina.codigos.find(x=>x.sku===body.sku);if(c&&typeof c.disponivel==='number'){c.disponivel-=body.quantidade;f.pagina.total-=body.quantidade;}}
   r=reply(st,data);
  }
  else if(u.pathname==='/api/estoque/consulta/produto'&&method==='GET'){
   r=f.getStatus===200?reply(200,{...f.pagina,sku:params.sku}):reply(f.getStatus,{detail:{code:'x',message:'do servidor'}});
  }else if(u.pathname==='/api/estoque/consulta/produto'&&method==='PUT'){
   if(f.putStatus===200){
    // O servidor de mentira grava o que veio e devolve a página nova, como o de verdade.
    const {sku,versao,...mudou}=body,m=f.pagina.medidas;
    for(const k of ['comprimento','largura','altura','peso'])if(k in mudou){m[k]=mudou[k]===null?null:String(mudou[k]).replace(',','.');delete mudou[k];}
    if('cor_id' in mudou)f.pagina.cor=mudou.cor_id===AZUL?'Azul':mudou.cor_id===PRETO?'Preto':null;
    if('garantia_meses' in mudou)mudou.garantia_meses=mudou.garantia_meses===null?null:Number(mudou.garantia_meses);
    Object.assign(f.pagina,mudou,{versao:versao+1});
    r=reply(200,{...f.pagina,sku,avisos:f.avisos||[]});
   }else r=reply(f.putStatus,f.putResposta??{detail:{code:'product_conflict',message:'O produto mudou. Atualize a página antes de salvar.'}});
  }else r=reply(404,{});
  if(f.hold&&f.hold(u.pathname,method))return new Promise(res=>f.pending.push(()=>res(r)));
  return r;
 };
 w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};
 w.fetch=(url,options)=>f.handle(url,options);
 w.eval(code+`
;window.__cons={nivel:()=>erpNivel,barrados:()=>erpBarrados.slice(),pessoa:()=>erpPessoa,redesenhar:()=>render(),produto:()=>consProduto};`);
 await settle(14);
 // M-795 (11/12/2026): o Estoque abre no Gerente (a 1ª aba); os testes daqui são da aba Produtos de consulta.
 const aba=d.querySelector('[data-so-aba=consulta]');
 if(aba&&aba.getAttribute('aria-selected')!=='true'){aba.click();await settle(14);}
 const e={dom,w,d,f,n:w.__cons};
 e.caminhos=()=>f.calls.map(c=>`${c.method} ${c.path}`);
 e.linhas=()=>[...d.querySelectorAll('[data-cons-row]')].map(tr=>[...tr.children].map(td=>td.textContent).join(' | '));
 e.abrir=async sku=>{d.querySelector(`[data-cons-abrir="${sku}"]`).click();await settle();};
 e.campo=k=>d.querySelector(`[data-cons-campo="${k}"]`);
 e.caixa=rotulo=>[...d.querySelectorAll('.cons-produto .product-head-cell>label')].find(l=>l.firstChild.textContent===rotulo)?.querySelector('input,select');
 e.digitar=(k,v)=>{const el=e.campo(k);el.value=v;el.dispatchEvent(new w.Event(el.tagName==='SELECT'?'change':'input',{bubbles:true}));};
 e.aviso=()=>d.querySelector('[data-cons-aviso]')?.textContent??null;
 e.puts=()=>f.calls.filter(c=>c.method==='PUT');
 return e;
}

test('Ver: clicar na Descrição abre a página do produto só para olhar, com o Custo só para ler; só a rota nova sai; Voltar devolve a lista',async()=>{
 const e=await abrirTela(EU),{d,f}=e;
 assert.equal(e.n.nivel(),'movimentacao');assert.equal(e.n.pessoa().produtosEditar,false);
 assert.deepEqual(e.linhas(),['Fone A001 | A001 | Preto | Novo | a001 | 422 | 5 | 427 | —','Mala <b>B009</b> | — | — | — | b009 | — | 0 | 0 | —']);
 // A lista continua sem Custo e sem caixa para mudar; a Descrição é o botão que abre a página.
 assert.ok(!/custo/i.test(d.getElementById('content').textContent));assert.equal(d.querySelector('[data-cons-corpo] input'),null);
 assert.deepEqual([...d.querySelectorAll('[data-cons-abrir]')].map(b=>[b.tagName,b.dataset.consAbrir,b.textContent]),[['BUTTON','a001.ci','Fone A001'],['BUTTON','b009.pi','Mala <b>B009</b>']]);
 assert.deepEqual(e.caminhos(),['GET /api/auth/me','GET /api/estoque/consulta']);

 await e.abrir('a001.ci');
 assert.deepEqual(e.caminhos(),['GET /api/auth/me','GET /api/estoque/consulta','GET /api/estoque/consulta/produto']);
 assert.deepEqual([f.calls[2].params,f.calls[2].credentials],[{sku:'a001.ci'},'same-origin']);
 const pagina=d.querySelector('.cons-produto');assert.ok(pagina);assert.equal(pagina.dataset.consProduto,'a001.ci');
 assert.equal(d.querySelector('[data-cons-tela]'),null,'a lista saiu');assert.equal(pagina.querySelector('h2').textContent,'Produto · a001.ci');
 // As divisões do cadastro do administrador, na mesma ordem, e a tabela das tags.
 assert.deepEqual([...pagina.querySelectorAll('.product-group-title')].map(h=>h.textContent),['DESCRIÇÃO','DIMENSÕES','CERTIFICADO','VENDA']);
 const rotulos=[...pagina.querySelectorAll('.product-head-cell>label')].map(l=>l.firstChild.textContent);
 assert.deepEqual(rotulos,['Descrição','Composição','Produto modelo','Produto modelo fabricante','Cor','Formato','Código (SKU)','Situação','Comprimento (cm)','Largura (cm)','Altura (cm)','Peso (kg)','EAN','Certificado','Modelo do certificado','Número','Validade','Garantia (meses)','Centro de custo','Categoria','Categoria de venda','Condição','Custo (R$)']);
 const valor=r=>e.caixa(r).value;
 assert.deepEqual(['Descrição','Produto modelo','Produto modelo fabricante','Cor','Formato','Código (SKU)','Situação','EAN','Certificado','Modelo do certificado','Número','Validade','Garantia (meses)','Centro de custo','Categoria','Categoria de venda','Condição','Custo (R$)'].map(valor),
  ['Fone A001 - Preto','A17','TWS-1','Preto','Simples','a001.ci','Ativado','7891000315507','Anatel 123','A001','123','2027-01-31','12','Celular','Fones','Acessórios','Novo','630,50']);
 // As medidas: a Real e a do Anúncio, lado a lado, com vírgula.
 assert.deepEqual([...pagina.querySelectorAll('[data-grupo=dimensoes] input')].map(i=>i.value),['16,50','17,00','8,00','','','','0,25','']);
 // Só para olhar: nenhuma caixa aberta, nenhum menu, nenhum botão além do Voltar e da aba Envio.
 assert.equal(pagina.querySelectorAll('input:not([disabled]),select:not([disabled]),textarea').length,0);
 assert.deepEqual([...pagina.querySelectorAll('button')].map(b=>b.textContent),['Voltar','Envio']);assert.equal(d.querySelector('[data-cons-salvar]'),null);
 // Sem Fiscal, fornecedor, Condição de venda e Prioridade.
 assert.ok(!/fiscal|ncm|duimp|fornecedor|condição de venda|prioridade|margem|compras/i.test(pagina.textContent));
 assert.deepEqual([...pagina.querySelectorAll('table.cons-envio tbody tr')].map(tr=>[...tr.children].map(td=>td.textContent)),[['.ci','a001.ci','422'],['.pi','a001.pi','5']]);
 assert.equal(pagina.querySelector('[data-cons-total]').textContent,'427');
 // Voltar: a lista de antes, sem pedir nada; a aba Produtos clicada também fecha a página (e relê a lista).
 d.querySelector('[data-cons-voltar]').click();await settle();
 assert.equal(d.querySelector('.cons-produto'),null);assert.equal(e.linhas().length,2);assert.equal(f.calls.length,3);
 await e.abrir('b009.pi');assert.equal(d.querySelector('.cons-produto').dataset.consProduto,'b009.pi');
 d.querySelector('[data-so-aba=consulta]').click();await settle();assert.equal(d.querySelector('.cons-produto'),null);assert.ok(d.querySelector('[data-cons-tela]'));
 assert.ok(e.caminhos().every(c=>['GET /api/auth/me','GET /api/estoque/consulta','GET /api/estoque/consulta/produto'].includes(c)),'nada do ERP, nada do administrador');
 assert.equal(JSON.stringify(e.n.barrados()),'[]');
});

test('Ver: o que o servidor não manda (coluna fechada pelo grupo) não aparece; produto fora das tags e ERP fora avisam e não mostram dado',async()=>{
 const {cor_id,cor,produto_modelo_id,produto_modelo,condicao,total,...semColunas}=PAGINA;
 const e=await abrirTela(EU,{pagina:{...semColunas,kit:true,codigos:[{sku:'a001.ci',tag_envio:'.ci'}]}}),{d,f}=e;
 await e.abrir('a001.ci');
 const pagina=d.querySelector('.cons-produto'),rotulos=[...pagina.querySelectorAll('.product-head-cell>label')].map(l=>l.firstChild.textContent);
 assert.ok(!rotulos.includes('Cor')&&!rotulos.includes('Produto modelo')&&!rotulos.includes('Condição'));assert.ok(rotulos.includes('Custo (R$)'));
 assert.deepEqual([...pagina.querySelectorAll('table.cons-envio thead th')].map(th=>th.textContent),['Tag de envio','Código']);assert.equal(pagina.querySelector('[data-cons-total]'),null);
 assert.equal(e.caixa('Formato').value,'Composto');assert.equal(pagina.querySelector('[data-grupo=dimensoes] .product-group-title').textContent,'DIMENSÕES · AUTOMÁTICO PELA ESTRUTURA');
 d.querySelector('[data-cons-voltar]').click();await settle();
 // 404: a mesma frase para fora das tags, inativo e inexistente; nenhum dado e nenhum "Tentar de novo".
 f.getStatus=404;await e.abrir('a001.ci');
 assert.equal(d.querySelector('[data-cons-produto-erro]').textContent,'Produto não encontrado.');assert.equal(d.querySelector('.cons-produto .product-head'),null);
 assert.ok(!d.querySelector('.cons-produto').textContent.includes('do servidor'));
 d.querySelector('[data-cons-voltar]').click();await settle();
 // 503: avisa e deixa tentar de novo; 403: sem acesso.
 f.getStatus=503;await e.abrir('a001.ci');
 assert.equal(d.querySelector('[data-cons-produto-erro]').textContent,'Não foi possível ler o produto. Tentar de novo');
 f.getStatus=200;d.querySelector('[data-cons-reler]').click();await settle();assert.ok(d.querySelector('.cons-produto .product-head'));
 d.querySelector('[data-cons-voltar]').click();await settle();
 f.getStatus=403;await e.abrir('a001.ci');assert.equal(d.querySelector('[data-cons-produto-erro]').textContent,'Você não tem acesso aos produtos do Estoque.');
});

test('Editar: só as caixas da lista abrem; o Salvar manda SÓ o que mudou, mostra o gravado e relê a lista',async()=>{
 const e=await abrirTela({...EU,erp_produtos_editar:true,permissions:{estoque_produtos:{view:true,edit:true}}},{pagina:EDITAVEL}),{d,f,w}=e;
 assert.equal(e.n.pessoa().produtosEditar,true);
 await e.abrir('a001.ci');
 const pagina=()=>d.querySelector('.cons-produto');
 // Abertas: exatamente os campos que o servidor listou. Código (SKU), Situação, Custo e o resto: travados.
 assert.deepEqual([...pagina().querySelectorAll('input:not([disabled]),select:not([disabled])')].map(i=>i.dataset.consCampo).sort(),CAMPOS);
 for(const r of ['Código (SKU)','Situação','Custo (R$)','Formato','Centro de custo','Categoria','Categoria de venda','Condição','Certificado','Composição'])assert.equal(e.caixa(r).disabled,true,r);
 assert.equal(e.caixa('Custo (R$)').value,'630,50');
 assert.deepEqual([...e.campo('cor_id').options].map(o=>[o.value,o.textContent,o.selected]),[['','—',false],[AZUL,'Azul',false],[PRETO,'Preto',true]]);
 assert.deepEqual([...pagina().querySelectorAll('button')].map(b=>b.textContent),['Voltar','Salvar','Envio']);
 // Nada mexido: o Salvar não manda nada.
 d.querySelector('[data-cons-salvar]').click();await settle();assert.equal(e.aviso(),'Nada mudou.');assert.equal(e.puts().length,0);
 // Mexe em três campos (um volta ao que era: não vai). Um redesenho da tela não apaga o digitado.
 e.digitar('nome','  Fone A001 - Azul ');e.digitar('cor_id',AZUL);e.digitar('comprimento','18,5');e.digitar('ean','123');e.digitar('ean','7891000315507');
 assert.equal(e.aviso(),'');
 e.n.redesenhar();await settle();
 assert.deepEqual([e.campo('nome').value,e.campo('cor_id').value,e.campo('comprimento').value],['  Fone A001 - Azul ',AZUL,'18,5']);
 // Enter na caixa não manda formulário nenhum.
 const enviado=new w.Event('submit',{bubbles:true,cancelable:true});d.querySelector('[data-cons-form]').dispatchEvent(enviado);assert.equal(enviado.defaultPrevented,true);
 // Voltar com alteração sem salvar: avisa primeiro e fica.
 d.querySelector('[data-cons-voltar]').click();await settle();assert.ok(pagina());assert.match(e.aviso(),/alterações não salvas/);
 f.avisos=['Atenção: este EAN já está em outro produto.'];
 d.querySelector('[data-cons-salvar]').click();await settle();
 assert.equal(e.puts().length,1);
 assert.deepEqual([e.puts()[0].path,e.puts()[0].credentials],['/api/estoque/consulta/produto','same-origin']);
 assert.deepEqual(e.puts()[0].body,{sku:'a001.ci',versao:4,nome:'Fone A001 - Azul',cor_id:AZUL,comprimento:'18,5'});
 // A página com o que o servidor gravou, a versão nova guardada e o aviso (com o do EAN repetido: a frase do
 // servidor para quem tem cerca, sem o código e sem o nome do outro produto).
 assert.equal(e.aviso(),'Alterações salvas. Atenção: este EAN já está em outro produto.');
 assert.deepEqual([e.campo('nome').value,e.campo('cor_id').value,e.campo('comprimento').value,e.n.produto().dados.versao],['Fone A001 - Azul',AZUL,'18,50',5]);
 assert.equal(e.caminhos().filter(c=>c==='GET /api/estoque/consulta').length,2,'a lista foi relida');
 // Apagar a medida e a Garantia manda null; a Cor em "—" também. Agora sem nada pendente, o Voltar sai direto.
 e.digitar('altura','');e.digitar('peso','');e.digitar('garantia_meses','');e.digitar('cor_id','');
 d.querySelector('[data-cons-salvar]').click();await settle();
 assert.deepEqual(e.puts()[1].body,{sku:'a001.ci',versao:5,cor_id:null,garantia_meses:null,peso:null});
 d.querySelector('[data-cons-voltar]').click();await settle();assert.equal(pagina(),null);assert.equal(e.linhas().length,2);
 assert.ok(e.caminhos().every(c=>['GET /api/auth/me','GET /api/estoque/consulta','GET /api/estoque/consulta/produto','PUT /api/estoque/consulta/produto'].includes(c)));
 assert.equal(JSON.stringify(e.n.barrados()),'[]');
});

test('Editar: a recusa do servidor aparece com a frase dele e o digitado fica; dois cliques no Salvar mandam um só',async()=>{
 const e=await abrirTela({...EU,erp_produtos_editar:true},{pagina:EDITAVEL}),{d,f}=e;
 await e.abrir('a001.ci');
 e.digitar('nome','Outro nome');
 f.putStatus=409;d.querySelector('[data-cons-salvar]').click();await settle();
 assert.equal(e.aviso(),'O produto mudou. Atualize a página antes de salvar.');assert.ok(d.querySelector('[data-cons-aviso]').classList.contains('error'));
 assert.equal(e.campo('nome').value,'Outro nome');assert.equal(e.n.produto().dados.versao,4);
 // Sem frase do servidor: 403 = o grupo só consulta; outro erro = não gravou.
 f.putStatus=403;f.putResposta={detail:{code:'sem_editar'}};d.querySelector('[data-cons-salvar]').click();await settle();
 assert.equal(e.aviso(),'Seu grupo só consulta os produtos. Nada foi gravado.');
 f.putStatus=500;f.putResposta={};d.querySelector('[data-cons-salvar]').click();await settle();
 assert.equal(e.aviso(),'Não foi possível salvar agora. Nada foi gravado.');
 // Mexer de novo limpa o aviso; com o envio no ar, o segundo clique não manda outro e o botão fica travado.
 e.digitar('nome','Outro nome 2');assert.equal(e.aviso(),'');
 f.putStatus=200;f.putResposta=null;f.hold=(p,m)=>m==='PUT';const antes=e.puts().length;
 d.querySelector('[data-cons-salvar]').click();d.querySelector('[data-cons-salvar]').click();await settle();
 assert.equal(e.puts().length,antes+1);assert.equal(d.querySelector('[data-cons-salvar]').disabled,true);assert.equal(e.aviso(),'Salvando…');
 f.hold=null;f.pending.splice(0).forEach(soltar=>soltar());await settle();
 assert.equal(e.aviso(),'Alterações salvas.');assert.equal(e.campo('nome').value,'Outro nome 2');assert.equal(d.querySelector('[data-cons-salvar]').disabled,false);
});

test('nivel.js: a rota nova só sai para quem tem a aba Produtos; as rotas do administrador continuam barradas',async()=>{
 // Só a Movimentação (sem a caixinha de Estoque — aba Produtos): a rota nova nem sai do navegador.
 const so=await abrirTela({...EU,erp_produtos:false,erp_produtos_editar:true,erp_movimentacao:true,permissions:{controle_estoque:{view:true}}});
 assert.equal(so.n.pessoa().produtosEditar,false,'Editar sem a aba não vale');
 await assert.rejects(so.w.fetch('/api/estoque/consulta/produto?sku=a001.ci'),/Fora do acesso/);
 await assert.rejects(so.w.fetch('/api/estoque/consulta/produto',{method:'PUT',body:'{}'}),/Fora do acesso/);
 assert.deepEqual(plain(so.n.barrados()),['/api/estoque/consulta/produto','/api/estoque/consulta/produto']);
 assert.ok(!so.caminhos().some(c=>c.includes('/consulta/produto')));
 // Com a aba Produtos: a rota nova sai; produto-regras, o ERP e um caminho com o código não.
 const e=await abrirTela(EU);
 assert.equal((await e.w.fetch('/api/estoque/consulta/produto?sku=a001.ci')).status,200);
 for(const rota of ['/api/produto-regras/a001.ci','/api/erp-local/commands','/api/erp-local/state','/api/estoque/consulta/produto/a001.ci','/api/estoque/consulta/produtos'])await assert.rejects(e.w.fetch(rota,{method:'PUT',body:'{}'}),/Fora do acesso/,rota);
 assert.equal(e.n.barrados().length,5);
});

// ─── 17/12/2026 (Eduardo: "preciso que aquele negocio de incluir na manutenção, nao fique so para admin") ─────────────
// O botão Manutenção de cada código da página do produto: só com a caixinha do grupo (o /me traz
// erp_manutencao_do_estoque, a linha Pedidos › Manutenção "editar"); manda o código, a quantidade e o defeito com a chave
// da janela; sem resposta, repete com a MESMA chave; recusa troca a chave; o Disponível relê.
const EU_MAN={...EU,erp_manutencao_do_estoque:true,permissions:{estoque_produtos:{view:true},pedidos_manutencao:{view:true,edit:true}}};
const MAN='/api/pedidos-venda/manutencao/do-estoque';
const manDialogo=e=>e.d.getElementById('cons-manutencao-dialog');
async function manMandar(e,{qtd='1',defeito=''}={}){
 const form=e.d.getElementById('cons-manutencao-form');form.elements.quantidade.value=qtd;form.elements.observacao.value=defeito;
 form.dispatchEvent(new e.w.Event('submit',{bubbles:true,cancelable:true}));await settle(16);
}

test('Manutenção: sem a caixinha do grupo não há botão e a rota fica barrada; kit também não tem botão',async()=>{
 const e=await abrirTela(EU),{d}=e;
 assert.equal(e.n.pessoa().manutencaoDoEstoque,false);
 await e.abrir('a001.ci');
 assert.equal(d.querySelector('[data-cons-manutencao]'),null);
 assert.deepEqual([...d.querySelectorAll('table.cons-envio thead th')].map(th=>th.textContent),['Tag de envio','Código','Disponível']);
 await assert.rejects(e.w.fetch(MAN,{method:'POST',body:'{}'}));assert.equal(JSON.stringify(e.n.barrados()),JSON.stringify([MAN]));
 // A caixinha sem a aba Produtos não vale.
 const s=await abrirTela({...EU_MAN,erp_produtos:false,erp_movimentacao:true});assert.equal(s.n.pessoa()?.manutencaoDoEstoque,false);
 // Kit: sem botão, mesmo com a caixinha.
 const k=await abrirTela(EU_MAN,{pagina:{...PAGINA,kit:true}});await k.abrir('a001.ci');
 assert.equal(k.d.querySelector('[data-cons-manutencao]'),null);
});

test('Manutenção: com a caixinha, cada código tem o botão; a janela manda código, quantidade e defeito; o Disponível relê',async()=>{
 const e=await abrirTela(EU_MAN),{d,f}=e;
 assert.equal(e.n.pessoa().manutencaoDoEstoque,true);
 await e.abrir('a001.ci');
 assert.deepEqual([...d.querySelectorAll('table.cons-envio thead th')].map(th=>th.textContent),['Tag de envio','Código','Disponível','Manutenção']);
 assert.deepEqual([...d.querySelectorAll('[data-cons-manutencao]')].map(b=>[b.dataset.consManutencao,b.textContent]),[['a001.ci','Manutenção'],['a001.pi','Manutenção']]);
 d.querySelector('[data-cons-manutencao="a001.pi"]').click();await settle();
 const dlg=manDialogo(e);assert.ok(dlg);assert.match(dlg.textContent,/a001\.pi/);assert.match(dlg.textContent,/Pedidos › Manutenção/);
 // Quantidade errada: nada sai.
 await manMandar(e,{qtd:'0'});assert.equal(f.calls.filter(c=>c.path===MAN).length,0);
 assert.equal(dlg.querySelector('[data-cons-man-erro]').textContent,'Quantidade precisa ser um número inteiro de 1 a 100.');
 await manMandar(e,{qtd:'2',defeito:'  rodinha quebrada '});
 const envios=f.calls.filter(c=>c.path===MAN);assert.equal(envios.length,1);
 assert.deepEqual([envios[0].body,envios[0].credentials],[{sku:'a001.pi',quantidade:2,observacao:'rodinha quebrada'},'same-origin']);
 assert.ok(f.manChaves[0]&&f.manChaves[0].length>=8);
 assert.equal(manDialogo(e),null,'a janela fechou');
 // A página relida mostra o Disponível novo e o aviso do servidor.
 assert.deepEqual([...d.querySelectorAll('table.cons-envio tbody tr')].map(tr=>[...tr.children].slice(0,3).map(td=>td.textContent)),[['.ci','a001.ci','422'],['.pi','a001.pi','3']]);
 assert.equal(e.aviso(),'a001.pi saiu do estoque e está em Pedidos › Manutenção.');
 assert.equal(JSON.stringify(e.n.barrados()),'[]');
});

test('Manutenção: sem resposta repete com a mesma chave; recusa mostra a frase do servidor e troca a chave',async()=>{
 const e=await abrirTela(EU_MAN),{d,f}=e;
 await e.abrir('a001.ci');
 d.querySelector('[data-cons-manutencao="a001.ci"]').click();await settle();
 f.man=[[0,null],[503,{detail:{code:'estoque_fora',message:'Sem resposta do Estoque. Tente de novo sem mudar nada: a peça não sai duas vezes.'}}],[422,{detail:{code:'estoque_recusou',message:'Saldo insuficiente: disponível 1.'}}],[404,{detail:{code:'produto_nao_encontrado',message:'Produto não encontrado.'}}]];
 await manMandar(e);const erro=()=>manDialogo(e).querySelector('[data-cons-man-erro]').textContent;
 assert.equal(erro(),'Sem resposta do Estoque. Tente de novo sem mudar nada: a peça não sai duas vezes.');
 await manMandar(e);assert.match(erro(),/não sai duas vezes/);
 assert.equal(f.manChaves[0],f.manChaves[1],'sem resposta: a mesma chave');
 await manMandar(e);assert.equal(erro(),'Saldo insuficiente: disponível 1.');
 assert.equal(f.manChaves[2],f.manChaves[1],'a recusa veio com a chave de antes');
 await manMandar(e);assert.equal(erro(),'Produto não encontrado.');
 assert.notEqual(f.manChaves[3],f.manChaves[2],'depois da recusa, chave nova');
 assert.ok(manDialogo(e),'a janela continua aberta');
 assert.deepEqual(e.n.produto().dados.codigos.map(c=>c.disponivel),[422,5],'nada saiu');
});

test('Manutenção (revisão): a releitura que falha deixa a página de antes com o aviso; dois Mandar = um envio; a janela fechada no meio manda o resultado para o topo',async()=>{
 const e=await abrirTela(EU_MAN),{d,f}=e;
 await e.abrir('a001.ci');
 // 1) 200 e a releitura da página falha: a página continua, com o aviso do servidor.
 d.querySelector('[data-cons-manutencao="a001.pi"]').click();await settle();
 f.getStatus=503;await manMandar(e);
 assert.equal(manDialogo(e),null);assert.ok(d.querySelector('.cons-produto table.cons-envio'),'a página de antes ficou');
 assert.equal(e.aviso(),'a001.pi saiu do estoque e está em Pedidos › Manutenção.');
 f.getStatus=200;
 // 2) Dois Mandar seguidos com o envio parado: um só POST.
 d.querySelector('[data-cons-manutencao="a001.pi"]').click();await settle();
 const antes=f.calls.filter(c=>c.path===MAN).length;
 f.hold=(p,m)=>p===MAN&&m==='POST';
 // A resposta do dublê sai na hora do pedido (só a entrega fica parada): "sem resposta".
 f.man=[[503,{detail:{code:'estoque_fora',message:'x'}}]];
 const form=d.getElementById('cons-manutencao-form');
 form.dispatchEvent(new e.w.Event('submit',{bubbles:true,cancelable:true}));await settle(4);
 form.dispatchEvent(new e.w.Event('submit',{bubbles:true,cancelable:true}));await settle(4);
 assert.equal(f.calls.filter(c=>c.path===MAN).length,antes+1);
 // 3) A janela some no meio (o 2º ESC do Chrome) e a resposta é "sem resposta": vai para o topo da página.
 manDialogo(e).remove();
 f.hold=null;for(const solta of f.pending.splice(0))solta();await settle(16);
 assert.equal(manDialogo(e),null);
 assert.equal(e.aviso(),'a001.pi: sem resposta do Estoque. Antes de mandar de novo, confira em Pedidos › Manutenção se a peça entrou.');
 assert.ok(d.querySelector('[data-cons-aviso]').classList.contains('error'));
});
