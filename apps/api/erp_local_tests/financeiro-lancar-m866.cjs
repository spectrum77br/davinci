// M-866 (14/12/2026): a janela "Financeiro" (static/financeiro-lancar.js) que a Manutenção e a Devolução abrem, com as
// telas de verdade (os arquivos na ordem do index.html) num navegador de mentira (jsdom) e as rotas no formato de
// routers/manutencao_financeiro.py e routers/financeiro_regras.py. O cálculo, as travas e o dinheiro de verdade ficam
// no pytest (tests/test_manutencao_financeiro_m865.py).
// Aqui: o que abre (fornecedores A–Z, hoje, centro só leitura, a regra, as linhas, o total com sinal e cor); Salvar
// regra (refaz a conta; com a regra mudada e não salva o Lançar espera); lançar (o corpo, a chave, um envio só, a mesma
// chave no reenvio); as recusas dentro da janela (total_mudou refaz a prévia; as outras avisam quem abriu); Cancelar,
// ×, Esc e clique fora; enviando nada fecha; nenhum style="" (o ERP recusa) e nenhum texto citando o Bling.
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
const {fake}=require('./pedidos2_dubles.cjs');
const PREVIA='/api/teste/financeiro/previa',LANCAR='/api/teste/financeiro',REGRA='/api/financeiro/regras/manutencao',AGENTES='/api/financeiro/parceiros';
const SEM_RESPOSTA='Pode ter sido gravado: repita o MESMO envio para conferir (nada é lançado duas vezes).';
const FORNECEDORES=[{id:'f-z',nome:'Zeta Peças'},{id:'f-a',nome:'Água Viva Serviços'},{id:'f-b',nome:'bruno técnico'}];
// As 3 peças do exemplo do pedido: 1, 6 e 66 dias; com 30 dias e R$ 10,00 o total é + R$ 10,00.
const LINHAS=[
 {id:'p1',pedido:'2000018509205724',descricao:'Uranyx F105 <b>12.64</b>',tecnico:'Ozarias',entrada:'2026-12-08T13:00:00+00:00',finalizado:'2026-12-10T01:30:00+00:00',dias:1},
 {id:'p2',pedido:'261028QWSD5BTF',descricao:'Uranyx A17',tecnico:null,entrada:'2026-12-01',finalizado:'2026-12-07',dias:6},
 {id:'p3',pedido:null,descricao:null,tecnico:'Bogota',entrada:'2026-10-01T12:00:00+00:00',finalizado:'2026-12-06T12:00:00+00:00',dias:66},
];
function servidor(){
 const s={regra:{prazo_dias:30,no_prazo:10,fora_prazo:10},fornecedores:FORNECEDORES,resp:{},chamadas:[],n:0};
 s.previa=()=>{const linhas=LINHAS.map(l=>({...l,situacao:l.dias<=s.regra.prazo_dias?'No prazo':'Fora do prazo',valor:l.dias<=s.regra.prazo_dias?s.regra.no_prazo:-s.regra.fora_prazo}));return {linhas,total:linhas.reduce((n,l)=>n+l.valor,0),centro_custo:'Celular',regra:{...s.regra}};};
 const r=(status,data)=>({ok:status<400,status,headers:{get:()=>null},json:async()=>{if(data===undefined)throw new Error('vazio');return JSON.parse(JSON.stringify(data));}});
 s.rotas=async({u,method,body,f})=>{
  const p=u.pathname;if(![PREVIA,LANCAR,REGRA,AGENTES].includes(p))return null;
  s.chamadas.push({p,q:u.search,method,body,chave:f.calls.at(-1).headers['Idempotency-Key']});
  const fila=s.resp[`${method} ${p}`],fora=Array.isArray(fila)?fila.shift():null;
  if(fora==='cai')throw new TypeError('Failed to fetch');
  if(fora)return r(...fora);
  if(p===AGENTES)return r(200,s.fornecedores);
  if(p===REGRA&&method==='PUT'){s.regra={...body};return r(200,{tabela:'manutencao',regra:s.regra});}
  if(p===PREVIA)return r(200,s.previa());
  if(p===LANCAR)return r(201,{conta_id:'c-1',lancado_em:'2026-12-14T18:00:00+00:00',total:s.previa().total,linhas:body.ids.length});
 };
 return s;
}
const OPCOES={tabela:'manutencao',subtitulo:'3 peças finalizadas · uma conta a pagar com o total',corpo:{ids:['p1','p2','p3']},rotas:{previa:PREVIA,lancar:LANCAR},
 regra:{titulo:'Regra da Manutenção',texto:'Da Data (entrada) até o Finalizado',campos:[{chave:'prazo_dias',rotulo:'Prazo (dias)',tipo:'inteiro'},{chave:'no_prazo',rotulo:'No prazo + R$',tipo:'dinheiro'},{chave:'fora_prazo',rotulo:'Fora do prazo − R$',tipo:'dinheiro'}]},
 colunas:[{chave:'pedido',rotulo:'Pedido'},{chave:'descricao',rotulo:'Descrição'},{chave:'tecnico',rotulo:'Técnico'},{chave:'entrada',rotulo:'Data',tipo:'data'},{chave:'finalizado',rotulo:'Finalizado',tipo:'datahora'},{chave:'dias',rotulo:'Dias',tipo:'inteiro'},{chave:'situacao',rotulo:'Situação'},{chave:'valor',rotulo:'Valor',tipo:'valor'}],
 mostrarCentro:true,nota:'Ao lançar: uma conta na Financeiro › Contas › Pagar.'};
async function setup({prepara,opcoes={}}={}){
 const dom=new JSDOM(html,{url:'http://127.0.0.1:8765/erp?embed=1#orders/store',runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,d=w.document,s=servidor();prepara?.(s);
 const f=fake({rotas:s.rotas});
 w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};w.scrollTo=()=>{};
 w.fetch=(url,options)=>f.handle(url,options);w.eval(code);await settle();
 const e={dom,w,d,f,s,lancou:[],recusou:[]};
 e.abrir=()=>{e.retorno=w.finLancarAbrir({...OPCOES,aoLancar:r=>e.lancou.push([r,!!e.j()]),aoRecusar:x=>e.recusou.push([x.code,x.status,x.message]),...opcoes});return e.retorno;};
 e.j=()=>d.getElementById('fin-lancar');e.q=x=>e.j()?.querySelector(x);e.qa=x=>[...(e.j()?.querySelectorAll(x)||[])];
 e.chamadas=(p,m)=>s.chamadas.filter(c=>c.p===p&&(!m||c.method===m));
 e.ir=()=>e.q('[data-fin-lancar-ir]');e.falta=()=>e.q('[data-fin-lancar-falta]').textContent;e.total=()=>e.q('[data-fin-lancar-total]').textContent;
 e.erro=()=>{const b=e.q('.p2-dialog-error');return b&&!b.hidden?b.textContent:'';};
 e.regra=k=>e.q(`[data-fin-lancar-regra="${k}"]`);e.salvar=()=>e.q('[data-fin-lancar-salvar]');
 e.type=(el,v)=>{el.focus();el.value=v;el.dispatchEvent(new w.Event('input',{bubbles:true}));};
 e.escolher=(v='f-b')=>{const x=e.q('[data-fin-lancar-agente]');x.value=v;x.dispatchEvent(new w.Event('change',{bubbles:true}));};
 e.key=(el,key)=>{const ev=new w.KeyboardEvent('keydown',{key,bubbles:true,cancelable:true});el.dispatchEvent(ev);return ev;};
 e.fundo=()=>{for(const t of ['mousedown','click'])e.j().dispatchEvent(new w.MouseEvent(t,{bubbles:true}));};
 e.notice=()=>d.getElementById('notice').textContent;
 e.abrir();await settle();
 return e;
}

test('M-866: the window opens with the suppliers A–Z, today, the read-only centro, the saved rule, the rows (dates in Brasília, "—" for empty, text escaped) and the signed total', async()=>{
 const e=await setup();
 assert.equal(e.retorno,e.j(),'devolve o <dialog>');
 assert.deepEqual([e.q('h2').textContent,e.q('.fin-lancar-sub').textContent],['Financeiro','3 peças finalizadas · uma conta a pagar com o total']);
 assert.deepEqual(e.qa('[data-fin-lancar-agente] option').map(o=>o.textContent),['Escolha o parceiro','Água Viva Serviços','bruno técnico','Zeta Peças']);
 assert.equal(e.q('[data-fin-lancar-vencimento]').value,new Date().toLocaleDateString('en-CA',{timeZone:'America/Sao_Paulo'}));
 const centro=e.q('[data-fin-lancar-centro]');assert.deepEqual([centro.tagName,centro.textContent],['OUTPUT','Celular']);
 assert.deepEqual([e.q('legend').textContent,e.qa('.fin-lancar-regra .fin-lancar-campo>span').map(x=>x.textContent)],['Regra da Manutenção',['Prazo (dias)','No prazo + R$','Fora do prazo − R$']]);
 assert.deepEqual(['prazo_dias','no_prazo','fora_prazo'].map(k=>e.regra(k).value),['30','10,00','10,00']);
 assert.deepEqual(e.qa('th').map(x=>x.textContent),OPCOES.colunas.map(c=>c.rotulo));
 assert.deepEqual(e.qa('tbody tr').map(tr=>[...tr.children].map(td=>td.textContent)),[
  ['2000018509205724','Uranyx F105 <b>12.64</b>','Ozarias','08/12/2026','09/12/2026 22:30','1','No prazo','+ R$ 10,00'],
  ['261028QWSD5BTF','Uranyx A17','—','01/12/2026','07/12/2026','6','No prazo','+ R$ 10,00'],
  ['—','—','Bogota','01/10/2026','06/12/2026 09:00','66','Fora do prazo','− R$ 10,00']]);
 assert.equal(e.qa('tbody b').length,0,'o texto da peça não vira HTML');
 assert.ok(e.qa('tbody tr').every(tr=>tr.children[0].classList.contains('is-pedido')),'o número do pedido não quebra');
 assert.deepEqual(e.qa('tbody .fin-lancar-valor').map(x=>x.classList.contains('is-neg')?'vermelho':x.classList.contains('is-pos')?'verde':'—'),['verde','verde','vermelho']);
 assert.deepEqual([e.total(),e.q('[data-fin-lancar-total]').classList.contains('is-pos')],['+ R$ 10,00',true]);
 // M-1104: a lista é a dos parceiros ATIVOS (?ativos=1) e o campo diz Parceiro.
 assert.deepEqual(e.chamadas(AGENTES,'GET').map(c=>c.q),['?ativos=1']);
 assert.deepEqual([e.q('.fin-lancar-topo .fin-lancar-campo>span').textContent,e.q('[data-fin-lancar-agente]').getAttribute('aria-label')],['Parceiro *','Parceiro']);
 assert.equal(/fornecedor/i.test(e.q('.fin-lancar-topo').textContent),false);
 // O Lançar espera o parceiro (e diz).
 assert.deepEqual([e.ir().disabled,e.falta()],[true,'Escolha o parceiro.']);
 e.escolher();assert.deepEqual([e.ir().disabled,e.falta()],[false,'']);
 e.type(e.q('[data-fin-lancar-vencimento]'),'');assert.deepEqual([e.ir().disabled,e.falta()],[true,'Escolha o vencimento.']);
 // Nada de style="" (o ERP no ar recusa) nem texto citando o Bling.
 assert.equal(e.j().outerHTML.includes('style='),false);assert.equal(/bling/i.test(e.j().textContent),false);
 assert.deepEqual(e.chamadas(PREVIA,'POST').map(c=>c.body),[{ids:['p1','p2','p3']}]);
});

test('M-866: Salvar regra — a changed and unsaved rule holds the Lançar; the PUT sends the numbers, the table and the total are redone; the negative total is red; a wrong number does not save', async()=>{
 const e=await setup();e.escolher();
 assert.equal(e.salvar().disabled,true,'nada mudou');
 e.type(e.regra('fora_prazo'),'35,5');
 assert.deepEqual([e.ir().disabled,e.falta(),e.salvar().disabled,e.total()],[true,'Salve a regra antes de lançar.',false,'+ R$ 10,00']);
 e.type(e.regra('fora_prazo'),'10');assert.deepEqual([e.ir().disabled,e.salvar().disabled],[false,true],'10 = 10,00: não mudou');
 for(const ruim of ['','abc','-5','1,234','10.5.1'])  {e.type(e.regra('fora_prazo'),ruim);assert.deepEqual([e.salvar().disabled,e.ir().disabled,e.regra('fora_prazo').classList.contains('is-invalido')],[true,true,true],ruim);}
 e.type(e.regra('fora_prazo'),'1.035,50');e.salvar().click();
 assert.deepEqual([e.salvar().textContent,e.j().dataset.busy],['Salvando…','1']);
 await settle();
 assert.deepEqual(e.chamadas(REGRA,'PUT').map(c=>c.body),[{prazo_dias:30,no_prazo:10,fora_prazo:1035.5}]);
 assert.equal(e.chamadas(PREVIA).length,2);
 assert.deepEqual([e.total(),e.q('[data-fin-lancar-total]').classList.contains('is-neg')],['− R$ 1.015,50',true]);
 assert.deepEqual([e.regra('fora_prazo').value,e.q('[data-fin-lancar-salva]').hidden,e.ir().disabled],['1.035,50',false,false]);
 assert.equal(e.q('[data-fin-lancar-agente]').value,'f-b','o fornecedor escolhido continua');
 // Enter na regra salva; Enter no vencimento não lança.
 e.type(e.regra('prazo_dias'),'5');assert.equal(e.q('[data-fin-lancar-salva]').hidden,true);e.key(e.regra('prazo_dias'),'Enter');await settle();
 assert.equal(e.chamadas(REGRA,'PUT').length,2);assert.equal(e.qa('tbody tr')[1].children[6].textContent,'Fora do prazo');
 e.key(e.q('[data-fin-lancar-vencimento]'),'Enter');await settle();assert.equal(e.chamadas(LANCAR).length,0);
 // A recusa da regra fica na janela, e o que a pessoa escreveu também.
 e.s.resp[`PUT ${REGRA}`]=[[422,{detail:{code:'regra_invalida',message:'Prazo (dias): digite um número inteiro de 1 a 3650.'}}]];
 e.type(e.regra('prazo_dias'),'9999');e.salvar().click();await settle();
 assert.deepEqual([e.erro(),e.regra('prazo_dias').value,e.ir().disabled,e.j().dataset.busy],['Prazo (dias): digite um número inteiro de 1 a 3650.','9999',true,'']);
});

test('M-866: Lançar — one POST with the body, the total seen and the Idempotency-Key; everything is locked while sending; closes, then aoLancar', async()=>{
 const e=await setup();e.escolher();e.type(e.q('[data-fin-lancar-vencimento]'),'2026-12-20');
 e.f.hold(LANCAR);e.ir().click();e.ir().click();await settle();
 assert.deepEqual([e.ir().textContent,e.ir().disabled,e.j().dataset.busy],['Lançando…',true,'1']);
 assert.ok(e.qa('input,select,button').every(x=>x.disabled),'tudo travado');
 // Enviando, nada fecha: ×, Cancelar, Esc (teclado e navegador) e o fundo.
 e.q('[data-fin-lancar-fechar]').click();e.q('[data-fin-lancar-cancelar]').click();e.key(e.j(),'Escape');const c=new e.w.Event('cancel',{cancelable:true});e.j().dispatchEvent(c);e.fundo();
 assert.ok(e.j());assert.equal(c.defaultPrevented,true);
 assert.equal(e.abrir(),e.j(),'abrir de novo enviando devolve a mesma janela');
 e.f.release(LANCAR);await settle();
 const [envio,...mais]=e.chamadas(LANCAR,'POST');assert.equal(mais.length,0);
 assert.deepEqual(envio.body,{ids:['p1','p2','p3'],agente_id:'f-b',vencimento:'2026-12-20',total:10});
 assert.match(envio.chave,/^[0-9a-f-]{36}$/);
 assert.equal(e.j(),null);
 assert.deepEqual(e.lancou,[[{conta_id:'c-1',lancado_em:'2026-12-14T18:00:00+00:00',total:10,linhas:3},false]]);
 assert.deepEqual(e.recusou,[]);
 // A chave da janela que fechou não sobra.
 assert.equal(JSON.stringify({...e.w.sessionStorage}).includes(envio.chave),false);
});

test('M-866: no answer or 5xx — the phrase stays in the window and the resend carries the SAME key; another window is another key', async()=>{
 const e=await setup({prepara:s=>{s.resp[`POST ${LANCAR}`]=['cai',[503,{}]];}});e.escolher();
 e.ir().click();await settle();assert.deepEqual([e.erro(),e.ir().disabled,e.j().dataset.busy],[SEM_RESPOSTA,false,'']);
 e.ir().click();await settle();assert.equal(e.erro(),SEM_RESPOSTA);
 e.ir().click();await settle();assert.equal(e.j(),null);
 const chaves=e.chamadas(LANCAR).map(c=>c.chave);assert.equal(chaves.length,3);assert.equal(new Set(chaves).size,1);
 assert.deepEqual([e.lancou.length,e.recusou.length],[1,0]);
 e.abrir();await settle();e.escolher();e.ir().click();await settle();
 assert.equal(new Set(e.chamadas(LANCAR).map(c=>c.chave)).size,2);
 // Fechar sem saber se gravou: quem abriu relê a lista. Fechar depois de uma recusa certa, não.
 e.s.resp[`POST ${LANCAR}`]=['cai'];e.abrir();await settle();e.escolher();e.ir().click();await settle();
 assert.equal(e.recusou.length,0,'com a janela aberta, ainda dá para reenviar');
 e.q('[data-fin-lancar-cancelar]').click();assert.deepEqual([e.j(),e.recusou.length,e.lancou.length],[null,1,2]);
 e.s.resp[`POST ${LANCAR}`]=[[422,{detail:{code:'vencimento',message:'Escolha o vencimento.'}}]];e.abrir();await settle();e.escolher();e.ir().click();await settle();
 e.q('[data-fin-lancar-cancelar]').click();assert.equal(e.recusou.length,1);
});

test('M-866: o que a pessoa escreve na regra enquanto a janela relê não se perde: fica escrito e o Lançar espera o Salvar regra', async()=>{
 const e=await setup();e.escolher();e.type(e.regra('prazo_dias'),'5');
 e.f.hold(PREVIA);e.salvar().click();await settle();
 assert.equal(e.q('[data-fin-lancar-salva]').hidden,false);e.type(e.regra('no_prazo'),'12');
 e.f.release(PREVIA);await settle();
 assert.deepEqual([e.regra('prazo_dias').value,e.regra('no_prazo').value,e.ir().disabled,e.falta()],['5','12',true,'Salve a regra antes de lançar.']);
});

test('M-866: the refusals — total_mudou redoes the preview and waits for a new OK; a 409/404 of the rows tells who opened the window and nothing closes; a 422 and a 403 only show', async()=>{
 const e=await setup();e.escolher();
 e.s.resp[`POST ${LANCAR}`]=[[409,{detail:{code:'total_mudou',message:'O total mudou: confira e lance de novo.'}}]];
 e.s.regra.no_prazo=20;e.ir().click();await settle();
 assert.deepEqual([e.erro(),e.total(),e.regra('no_prazo').value,e.ir().disabled,e.recusou],['O total mudou: confira e lance de novo.','+ R$ 30,00','20,00',false,[]]);
 assert.equal(e.chamadas(LANCAR).length,1,'não lança sozinho o total novo');
 e.s.resp[`POST ${LANCAR}`]=[[409,{detail:{code:'ja_lancada',message:'A peça do pedido 1 já foi lançada em 14/12/2026.'}}],[404,{detail:{code:'peca_nao_encontrada',message:'Peça não encontrada: atualize a lista.'}}],[422,{detail:{code:'vencimento',message:'Escolha o vencimento.'}}],[403,{detail:{code:'admin_only'}}]];
 e.ir().click();await settle();assert.equal(e.erro(),'A peça do pedido 1 já foi lançada em 14/12/2026.');assert.ok(e.j());
 e.ir().click();await settle();e.ir().click();await settle();e.ir().click();await settle();
 assert.equal(e.erro(),'Só administrador pode fazer isso.');
 assert.deepEqual(e.recusou.map(x=>x.slice(0,2)),[['ja_lancada',409],['peca_nao_encontrada',404]]);
 assert.equal(e.lancou.length,0);
});

test('M-866: the preview or the suppliers did not come — the window says it, the Lançar stays off and "Tentar de novo" reads what is missing; no supplier registered is told', async()=>{
 const e=await setup({prepara:s=>{s.resp[`POST ${PREVIA}`]=[[409,{detail:{code:'ja_lancada',message:'Já foi lançada.'}}]];s.resp[`GET ${AGENTES}`]=['cai'];}});
 assert.deepEqual([e.erro(),e.ir().disabled,e.total(),e.qa('table').length,e.regra('no_prazo').disabled,e.recusou.map(x=>x[0])],['Já foi lançada.',true,'—',0,true,['ja_lancada']]);
 const tentar=e.q('[data-fin-lancar-tabela] [data-fin-lancar-reler]');assert.equal(tentar.textContent,'Tentar de novo');
 e.s.resp[`GET ${AGENTES}`]=['cai'];tentar.click();await settle();
 assert.deepEqual([e.erro(),e.total()],['Sem resposta do DaVinci. Tente de novo.','+ R$ 10,00']);
 const b=e.q('[data-fin-lancar-reler-fornecedores]');assert.equal(b.hidden,false);
 // A regra meio escrita não se perde ao reler.
 e.type(e.regra('no_prazo'),'77');b.click();await settle();
 assert.deepEqual([e.erro(),b.hidden,e.qa('[data-fin-lancar-agente] option').length,e.regra('no_prazo').value,e.falta()],['',true,4,'77','Salve a regra antes de lançar.']);
 const v=await setup({prepara:s=>{s.fornecedores=[];}});
 assert.deepEqual([v.ir().disabled,v.falta()],[true,'Nenhum parceiro ativo: inclua em Cadastros › Financeiro › Parceiro.']);
});

test('M-866: ×, Cancelar, Esc and a click outside close without sending; dragging from inside does not; the answer of a closed window is ignored', async()=>{
 const e=await setup();
 for(const fechar of [()=>e.q('[data-fin-lancar-fechar]').click(),()=>e.q('[data-fin-lancar-cancelar]').click(),()=>e.key(e.q('[data-fin-lancar-vencimento]'),'Escape'),()=>e.fundo()]){if(!e.j()){e.abrir();await settle();}fechar();assert.equal(e.j(),null);}
 // O 2º clique do clique duplo no botão que abriu cai no fundo: não fecha. Arrastar de dentro para fora também não.
 e.abrir();await settle();for(const t of ['mousedown','click'])e.j().dispatchEvent(new e.w.MouseEvent(t,{bubbles:true,detail:2}));assert.ok(e.j());
 e.q('.fin-lancar-sub').dispatchEvent(new e.w.MouseEvent('mousedown',{bubbles:true}));e.j().dispatchEvent(new e.w.MouseEvent('click',{bubbles:true}));assert.ok(e.j());
 e.key(e.j(),'Escape');
 e.f.hold(PREVIA);e.abrir();await settle();assert.equal(e.q('[data-fin-lancar-tabela]').textContent,'Carregando…');e.key(e.j(),'Escape');e.f.release(PREVIA);await settle();
 assert.equal(e.j(),null);assert.equal(e.chamadas(LANCAR).length,0);assert.equal(e.lancou.length,0);
});

test('M-867/M-868: the same window with another rule and columns (the Devolução) and without the centro', async()=>{
 const e=await setup({opcoes:{tabela:'devolucao',corpo:{pedidos:['1','2']},mostrarCentro:false,nota:'',regra:{titulo:'Regra da Devolução',texto:'',campos:[{chave:'fora_prazo',rotulo:'Valor por pedido (R$)',tipo:'dinheiro'}]},colunas:[{chave:'pedido',rotulo:'Pedido'},{chave:'valor',rotulo:'Valor',tipo:'valor',direita:true}]}});
 assert.equal(e.q('[data-fin-lancar-centro]'),null);assert.equal(e.qa('[data-fin-lancar-regra]').length,1);
 assert.deepEqual(e.chamadas(PREVIA)[0].body,{pedidos:['1','2']});
 assert.equal(e.qa('tbody tr')[0].children.length,2);
});

test('M-1048: a coluna Pedido leva o símbolo que a tela manda (col.marca, cru, antes do nº escapado); sem marca, ou a marca vazia, só o texto; outra coluna não usa marca', async()=>{
 const marca=l=>l.id==='p1'?'<span class="store-mark" title="ML"><svg viewBox="0 0 24 24" role="img" aria-label="ML"></svg></span>':l.id==='p2'?'':null;
 const colunas=OPCOES.colunas.map(c=>c.chave==='pedido'||c.chave==='descricao'?{...c,marca}:c);
 const e=await setup({opcoes:{colunas}});
 const cel=e.qa('tbody tr').map(tr=>tr.children[0]);
 assert.equal(cel[0].firstElementChild.className,'store-mark');assert.equal(cel[0].textContent,'2000018509205724');assert.ok(cel[0].classList.contains('is-pedido'));
 assert.deepEqual([cel[1].innerHTML,cel[2].innerHTML],['261028QWSD5BTF','—'],'marca vazia ou nula: só o texto');
 assert.equal(e.qa('tbody tr')[0].children[1].querySelector('.store-mark'),null,'a Descrição não leva marca');
 assert.equal(e.qa('tbody b').length,0,'o texto da peça continua escapado');
});
