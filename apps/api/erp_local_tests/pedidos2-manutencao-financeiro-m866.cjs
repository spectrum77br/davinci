// M-866 (Prévia 153, parte E, aprovada pelo dono em 14/12/2026): a coluna e o botão Financeiro da Pedidos ›
// Manutenção, com as telas de verdade (os arquivos na ordem do index.html) num navegador de mentira (jsdom), como o
// pedidos2-manutencao-m694.cjs. A janela tem os testes dela (financeiro-lancar-m866.cjs) e as rotas, o dinheiro e as
// travas ficam no pytest (tests/test_manutencao_financeiro_m865.py).
// Aqui: a coluna (a última; caixinha, caixinha desligada com a dica, ou a data); o botão depois do Atualizar ("Financeiro
// (3)"); a marca à parte da do Excel; o Layout e o Excel; nada para quem não é administrador nem no modo consulta; o que
// a Manutenção manda à janela; lançar (a data, a marca limpa, a lista relida); a recusa (a lista relida por baixo); a
// peça finalizada agora já pode ser marcada; as larguras; nenhum style="" e nenhum texto citando o Bling.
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
const code=scripts.map(name=>fs.readFileSync(path.join(assets,name),'utf8')).join('\n').replace("let pvSubaba=null;","let pvSubaba='pedidos';");
const realCss=['style.css','bling-layout.css'].map(f=>fs.readFileSync(path.join(assets,f),'utf8')).join('\n');
const doms=new Set();
afterEach(()=>{for(const dom of doms)dom.window.close();doms.clear();});
const settle=async(n=10)=>{for(let i=0;i<n;i++)await new Promise(r=>setImmediate(r));};
const {fake,MANUTENCAO,plain}=require('./pedidos2_dubles.cjs');
const ROTA='/api/pedidos-venda/manutencao',PREVIA=`${ROTA}/financeiro/previa`,LANCAR=`${ROTA}/financeiro`;
const ESPERA='Só peça finalizada: o serviço ainda não foi feito',DICA='Marque as peças finalizadas na coluna Financeiro';
// m2 e m5 finalizadas e livres; m1, m3 e m4 não finalizadas; m6 lançada em 14/12 (23:30 de Brasília = dia 15 em UTC).
const LISTA=[
 ...plain(MANUTENCAO).map(i=>({...i,financeiro_lancado_em:null,pode_financeiro:!!i.finalizado})),
 {...plain(MANUTENCAO[1]),id:'m6',pedido_marketplace:'587417757030843409',data:'2026-12-02',financeiro_lancado_em:'2026-12-15T02:30:00+00:00',pode_financeiro:false},
];
// O servidor do Financeiro no formato das rotas de verdade: `resp` troca a resposta do lançar; lançou, a lista mudou.
function servidor(s={}){
 Object.assign(s,{chamadas:[],resp:null,regra:{prazo_dias:30,no_prazo:10,fora_prazo:10}},s);
 const r=(status,data)=>({ok:status<400,status,headers:{get:()=>null},json:async()=>JSON.parse(JSON.stringify(data))});
 s.rotas=async({u,body,f})=>{
  const p=u.pathname;
  if(p==='/api/financeiro/parceiros')return r(200,[{id:'f-a',nome:'Oficina Exemplo'}]); // M-1104: a lista dos parceiros ativos
  if(p===PREVIA){s.chamadas.push(['previa',body]);return r(200,{linhas:body.ids.map(id=>{const i=f.manutencao.find(x=>x.id===id);return {id,pedido:i.pedido_marketplace,descricao:i.produto,tecnico:i.tecnico,entrada:i.entrada,finalizado:i.finalizado,dias:1,situacao:'No prazo',valor:10};}),total:body.ids.length*10,centro_custo:'Celular',regra:s.regra});}
  if(p===LANCAR){
   s.chamadas.push(['lancar',body]);
   if(s.resp)return r(...(typeof s.resp==='function'?s.resp(f,body):s.resp));
   for(const id of body.ids)Object.assign(f.manutencao.find(x=>x.id===id),{financeiro_lancado_em:'2026-12-14T18:00:00+00:00',pode_financeiro:false});
   return r(201,{conta_id:'c-1',lancado_em:'2026-12-14T18:00:00+00:00',total:body.ids.length*10,linhas:body.ids.length});
  }
  return null;
 };
 return s;
}
async function setup(opts={}){
 const s=servidor(),f=fake({podeFinanceiro:true,manutencao:LISTA,rotas:s.rotas,...opts});
 const dom=new JSDOM(opts.portao?html.replace('<body>','<body data-erp-portao="1" class="embedded">'):html,{url:'http://127.0.0.1:8765/erp?embed=1#orders/store',runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,d=w.document;
 w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};w.scrollTo=()=>{};
 w.HTMLDialogElement.prototype.showModal=function(){this.setAttribute('open','');};w.HTMLDialogElement.prototype.close=function(){this.removeAttribute('open');};
 const blobs=[];w.URL.createObjectURL=b=>{blobs.push(b);return 'blob:x';};w.URL.revokeObjectURL=()=>{};w.HTMLAnchorElement.prototype.click=()=>{};
 const tela={lista:0};Object.defineProperty(w.HTMLElement.prototype,'clientWidth',{configurable:true,get(){return this.matches?.('[data-pm-frame]')?tela.lista:0;}});
 const st=d.createElement('style');st.textContent=realCss;d.head.append(st);
 w.fetch=(url,options)=>f.handle(url,options);
 for(const [k,v] of Object.entries(opts.guardado||{}))w.localStorage.setItem(k,v);
 w.eval(code+';window.__pm={carregar:()=>pmCarregar(true),feito:(id,r)=>{pmFinFeito(id,r);pmDesenhar();}};');
 await settle(opts.portao?22:10);
 d.querySelector('[data-pv-subaba="manutencao"]').click();await settle();
 const e={w,d,f,s,blobs,tela};
 e.headers=()=>[...d.querySelectorAll('table[data-pm-grid] thead th:not(.pv-resto):not(.pv-pick)')].map(th=>th.textContent.trim());
 e.cell=id=>d.querySelector(`tr[data-pm-linha="${id}"] td.pm-financeiro`);
 e.caixa=id=>d.querySelector(`[data-pm-financeiro-pick="${id}"]`);
 e.marcar=(id,on=true)=>{const c=e.caixa(id);c.focus();c.checked=on;c.dispatchEvent(new w.Event('change',{bubbles:true}));};
 e.botao=()=>d.querySelector('[data-pm-financeiro]');
 e.janela=()=>d.getElementById('fin-lancar');
 e.lista=()=>f.calls.filter(c=>c.path===ROTA&&c.method==='GET').length;
 e.abrir=async()=>{e.botao().click();await settle();return e.janela();};
 e.lancar=async()=>{const j=e.janela(),sel=j.querySelector('[data-fin-lancar-agente]');sel.value='f-a';sel.dispatchEvent(new w.Event('change',{bubbles:true}));j.querySelector('[data-fin-lancar-ir]').click();await settle(20);};
 e.notice=()=>d.getElementById('notice');
 return e;
}
async function planilha(blob){
 const xml=/<sheetData>([\s\S]*?)<\/sheetData>/.exec(Buffer.from(await blob.arrayBuffer()).toString('utf8'))[1];
 return [...xml.matchAll(/<row r="(\d+)">([\s\S]*?)<\/row>/g)].map(([,,linha])=>[...linha.matchAll(/<c r="([A-Z]+)\d+"[^>]*>([\s\S]*?)<\/c>/g)].reduce((o,[,ref,corpo])=>({...o,[ref]:corpo.replace(/<[^>]+>/g,'')}),{}));
}

test('M-866: a coluna Financeiro é a última, centralizada: caixinha na finalizada, desligada com a dica na que espera, só o dia (de Brasília) na lançada',async()=>{
 const e=await setup(),{d,w}=e;
 assert.equal(e.headers().at(-1),'Financeiro');
 for(const id of ['m2','m5']){assert.equal(e.caixa(id).disabled,false,id);assert.equal(e.caixa(id).checked,false);assert.equal(e.cell(id).getAttribute('title'),null);}
 for(const id of ['m1','m3','m4']){assert.equal(e.caixa(id).disabled,true,id);assert.equal(e.cell(id).getAttribute('title'),ESPERA);}
 assert.deepEqual([e.cell('m6').textContent.trim(),e.cell('m6').getAttribute('title'),e.caixa('m6')],['14/12','Lançada na Contas a pagar em 14/12/2026',null]);
 assert.equal(w.getComputedStyle(e.cell('m2')).textAlign,'center');
 assert.equal(w.getComputedStyle(d.querySelector('th[data-column="financeiro"]')).textAlign,'center');
 assert.equal(w.getComputedStyle(d.querySelector('col[data-pm-col="financeiro"]')).width,'96px');
 assert.ok(!d.querySelector('[data-pv-manutencao]').innerHTML.includes('Bling'));
 assert.ok(!/ style=/.test(e.cell('m2').outerHTML+e.cell('m6').outerHTML+e.botao().outerHTML));
});

test('M-866: o botão vem logo depois do Atualizar; sem marca, desligado com a dica; com marcas, "Financeiro (2)" em destaque; a marca não se mistura com a do Excel e vale com o filtro escondendo a peça',async()=>{
 const e=await setup(),{d}=e;
 assert.equal(d.querySelector('.pm-bar [data-pm-atualizar]').nextElementSibling,e.botao());
 assert.deepEqual([e.botao().textContent,e.botao().disabled,e.botao().title,e.botao().classList.contains('is-filtered')],['Financeiro',true,DICA,false]);
 e.botao().click();await settle();assert.equal(e.janela(),null);
 e.marcar('m2');e.marcar('m5');await settle();
 assert.deepEqual([e.botao().textContent,e.botao().disabled,e.botao().classList.contains('is-filtered')],['Financeiro (2)',false,true]);
 assert.equal(d.activeElement,e.caixa('m5'),'o foco fica na caixinha marcada');
 assert.equal(d.querySelectorAll('[data-pm-pick]:checked').length,0,'a caixinha do Excel é outra');
 assert.match(d.querySelector('[data-pm-contagem]').textContent,/0 selecionados/);
 // A peça escondida por um filtro continua marcada (a janela mostra todas antes de lançar).
 d.querySelector('[data-pm-menu="plataforma"]').click();
 const ml=d.querySelector('[data-pm-opcao="plataforma"][value="ML"]');ml.checked=true;ml.dispatchEvent(new e.w.Event('change',{bubbles:true}));await settle();
 assert.equal(e.caixa('m2'),null);assert.equal(e.botao().textContent,'Financeiro (2)');
 e.marcar('m5',false);await settle();assert.equal(e.botao().textContent,'Financeiro (1)');
});

test('M-866: entra no Layout e no Excel (a data inteira ou a célula vazia); a ordem guardada de antes põe a coluna no fim; esconder vale só para quem a tem',async()=>{
 const e=await setup({guardado:{'erp.pedidos2.manutencao.colunas_ordem':JSON.stringify(['valor','entrada','produto','codigo','custo','tecnico','servico','finalizado'])}}),{d,w}=e;
 assert.deepEqual([e.headers()[1],e.headers().at(-1)],['Valor','Financeiro']);
 d.querySelector('[data-pm-excel]').click();await settle();
 const [cab,...linhas]=await planilha(e.blobs[0]),col=Object.keys(cab).find(k=>cab[k]==='Financeiro');
 assert.equal(col,Object.keys(cab).at(-1));
 assert.deepEqual(linhas.map(l=>l[col]).filter(Boolean),['14/12/2026']);
 d.querySelector('[data-pm-menu="layout"]').click();
 assert.equal([...d.querySelectorAll('[data-pm-layout-linha]')].at(-1).dataset.pmLayoutLinha,'financeiro');
 const caixa=d.querySelector('[data-pm-coluna="financeiro"]');caixa.checked=false;caixa.dispatchEvent(new w.Event('change',{bubbles:true}));await settle();
 assert.ok(!e.headers().includes('Financeiro'));
 d.querySelector('[data-pm-excel]').click();await settle();
 assert.ok(!Object.values((await planilha(e.blobs[1]))[0]).includes('Financeiro'));
});

test('M-866: quem não é administrador não vê nada (nem a coluna, nem o botão, nem no Layout e no Excel), mesmo com a escolha guardada no navegador; no modo consulta também não',async()=>{
 const guardado={'erp.pedidos2.manutencao.colunas':JSON.stringify({financeiro:false}),'erp.pedidos2.manutencao.colunas_ordem':JSON.stringify(['financeiro','entrada'])};
 // M-1015 (17/12/2026): quem tem a linha Pedidos dos grupos também tem a Manutenção (pedidos_manutencao; o /me:
 // erp_manutencao), como os grupos depois da migração 0687.
 const eu={id:'u-pi',name:'operador pi',role:'user',status:'active',permissions:{controle_estoque:{view:true,edit:true},erp_pedidos:{view:true},pedidos_manutencao:{view:true}},stock_tags:['pi'],erp:false,erp_movimentacao:false,erp_produtos:false,erp_pedidos:true,erp_manutencao:true,colunas:{}};
 const resposta=(status,data)=>({ok:status<400,status,headers:{get:()=>null},json:async()=>JSON.parse(JSON.stringify(data))});
 // A consulta: mesmo que a resposta trouxesse o pode_financeiro, a tela não mostra.
 const consulta={portao:true,podeEditar:false,rotas:({u})=>u.pathname==='/api/auth/me'?resposta(200,eu):u.pathname==='/api/pedidos-consulta/lista'?resposta(200,{items:[],total:0,offset:0,limit:50,situations:{},opcoes:{plataformas:[],contas:[],equipes:[]}}):null};
 for(const opts of [{podeFinanceiro:false,guardado},consulta]){
  const e=await setup(opts),{d}=e,nome=JSON.stringify(Object.keys(opts));
  assert.ok(e.headers().length>3,nome);assert.equal(!!d.querySelector('[data-pv-manutencao].pv-consulta'),!!opts.portao);assert.ok(!e.headers().includes('Financeiro'),nome);
  assert.equal(e.botao(),null,nome);assert.equal(d.querySelector('[data-pm-financeiro-pick]'),null,nome);
  assert.ok(!d.querySelector('[data-pv-manutencao]').textContent.includes('Financeiro'),nome);
  const layout=d.querySelector('[data-pm-menu="layout"]');
  if(layout){
   assert.ok(!layout.classList.contains('is-filtered'),`${nome}: a coluna que a pessoa não tem não acende o Layout`);
   layout.click();assert.equal(d.querySelector('[data-pm-coluna="financeiro"]'),null,nome);
  }
  const excel=d.querySelector('[data-pm-excel]');
  if(excel){excel.click();await settle();assert.ok(!Object.values((await planilha(e.blobs[0]))[0]).includes('Financeiro'));}
 }
});

test('M-866: a janela abre com as peças marcadas; lançar mostra a data, tira da marca, relê a lista e avisa o total',async()=>{
 const e=await setup(),{d}=e;e.marcar('m2');e.marcar('m5');
 const antes=e.lista(),j=await e.abrir();
 assert.match(j.textContent,/2 peças finalizadas · uma conta a pagar com o total/);
 assert.match(j.textContent,/Regra da Manutenção/);assert.match(j.textContent,/Da Data \(entrada\) até o Finalizado/);
 assert.deepEqual([...j.querySelectorAll('[data-fin-lancar-regra]')].map(i=>[i.dataset.finLancarRegra,i.value]),[['prazo_dias','30'],['no_prazo','10,00'],['fora_prazo','10,00']]);
 assert.deepEqual([...j.querySelectorAll('th')].map(t=>t.textContent),['Pedido','Descrição','Técnico','Data','Finalizado','Dias','Situação','Valor']);
 // A Data leva a hora (os dias são contados de 24 em 24 horas); o Finalizado, só o dia.
 assert.deepEqual([...j.querySelectorAll('tbody tr')].map(t=>t.cells[3].textContent),['07/12/2026 23:30','02/12/2026 14:00']);
 // M-1048: a coluna Pedido com o símbolo da plataforma da peça (pelo id da linha da prévia) antes do nº.
 assert.deepEqual([...j.querySelectorAll('tbody tr')].map(t=>[t.cells[0].firstElementChild?.className,t.cells[0].lastChild.textContent]),[['store-mark','261028QWSD5BTF'],['store-mark','2000019000000001']]);
 assert.ok([...j.querySelectorAll('tbody tr')].every(t=>/^\d{2}\/\d{2}\/\d{4}$/.test(t.cells[4].textContent)));
 assert.equal(j.querySelector('[data-fin-lancar-centro]').textContent,'Celular');
 assert.match(j.textContent,/Ao lançar: uma conta na Financeiro › Contas › Pagar, e a coluna Financeiro das peças mostra a data\./);
 await e.lancar();
 assert.deepEqual(e.s.chamadas[0],['previa',{ids:['m2','m5']}]);
 const [,corpo]=e.s.chamadas.find(([q])=>q==='lancar');
 assert.deepEqual([corpo.ids,corpo.agente_id,corpo.total],[['m2','m5'],'f-a',20]);
 assert.equal(e.janela(),null);assert.equal(e.lista(),antes+1);
 for(const id of ['m2','m5'])assert.deepEqual([e.cell(id).textContent.trim(),e.caixa(id)],['14/12',null]);
 assert.deepEqual([e.botao().textContent,e.botao().disabled],['Financeiro',true]);
 assert.deepEqual([e.notice().textContent,e.notice().classList.contains('error')],['Conta a pagar lançada: + R$ 20,00 (2 peças).',false]);
 assert.equal(d.querySelectorAll('[data-pm-financeiro-pick]:checked').length,0);
});

test('M-866: lançou e a releitura falhou: a data aparece mesmo assim, a peça não volta a ser marcada',async()=>{
 const e=await setup();e.marcar('m2');await e.abrir();
 e.f.manutencaoResp=[503,{}];await e.lancar();
 assert.deepEqual([e.cell('m2').textContent.trim(),e.caixa('m2'),e.botao().disabled],['14/12',null,true]);
});

test('M-866: a peça já lançada por outra pessoa: a frase fica na janela, a lista é relida por baixo e a peça sai da marca',async()=>{
 const e=await setup();e.marcar('m2');e.marcar('m5');await e.abrir();
 const frase='Peça já lançada no Financeiro. Pedido 261028QWSD5BTF.';
 e.s.resp=f=>{Object.assign(f.manutencao.find(x=>x.id==='m2'),{financeiro_lancado_em:'2026-12-14T17:00:00+00:00',pode_financeiro:false});return [409,{detail:{code:'ja_lancada',message:frase}}];};
 await e.lancar();
 assert.equal(e.janela().querySelector('.p2-dialog-error').textContent,frase);
 assert.deepEqual([e.cell('m2').textContent.trim(),e.botao().textContent,e.caixa('m5').checked],['14/12','Financeiro (1)',true]);
});

test('M-866: a peça finalizada agora, sem ler a lista de novo, já pode ser marcada; com o Tentar de novo pendente, ainda não',async()=>{
 const e=await setup();
 assert.equal(e.caixa('m1').disabled,true);
 e.w.__pm.feito('m1',{tentar_de_novo:true,finalizado:null,resumo:'A entrada está pendente.'});
 assert.equal(e.caixa('m1').disabled,true);
 e.w.__pm.feito('m1',{tentar_de_novo:false,finalizado:'2026-12-14',resumo:'Resolvido em 14/12/2026'});
 assert.equal(e.caixa('m1').disabled,false);assert.equal(e.cell('m1').getAttribute('title'),null);
 const outro=await setup({podeFinanceiro:false,manutencao:MANUTENCAO});
 outro.w.__pm.feito('m1',{tentar_de_novo:false,finalizado:'2026-12-14',resumo:'x'});assert.equal(outro.cell('m1'),null);
});
