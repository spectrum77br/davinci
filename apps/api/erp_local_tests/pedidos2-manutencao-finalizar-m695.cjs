// M-695 (Prévia 130, Parte C, aprovada pelo dono em 09/12/2026; 10/12/2026): o Finalizar da subaba Manutenção da tela
// Pedidos do ERP, com as telas de verdade (os arquivos na ordem do index.html) num navegador de mentira (jsdom), como o
// pedidos2-manutencao-m694.cjs. As rotas são dublês no formato do contrato (m695_contrato.md, em pedidos2_dubles.cjs:
// PREVIAS e finalizarDuble); a rota de verdade, a entrada no Estoque, o z e a trava ficam no pytest do servidor.
// Aqui: a coluna Finalizado (botão, data e dica); a janela (×, "Pedido N", a linha única, as outras peças, o aviso do
// valor vazio); as caixinhas Novo | Salvado (escolha única, obrigatória); o Novo num armazém, em vários (caixinhas com
// o nome do armazém, origem marcada, nunca seletor com seta), a mala sem tag excluída (reabilita), sem cadastro, já z
// e nenhum armazém ativo (desligado com o aviso); o código SEMPRE sem a tag de envio e o armazém à parte, só no
// "Volta para" (a janela manda o armazém, nunca o código com a tag); o
// Salvado criar/voltar/criar_mesmo_codigo e os campos que faltam; fechar sem gravar (×, Cancelar, Esc, fundo); o
// envio ("Finalizando…", um envio só, a mesma Idempotency-Key no reenvio, Esc travado); o aviso final; as recusas
// 409/422 (a mensagem do servidor); o modo consulta sem botão.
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
const realCss=['style.css','bling-layout.css'].map(f=>fs.readFileSync(path.join(assets,f),'utf8')).join('\n');
const doms=new Set();
afterEach(()=>{for(const dom of doms)dom.window.close();doms.clear();});
const settle=async(n=10)=>{for(let i=0;i<n;i++)await new Promise(r=>setImmediate(r));};
const {fake,MANUTENCAO_M695}=require('./pedidos2_dubles.cjs');
const ROTA='/api/pedidos-venda/manutencao';
const DICA='Escolher se o produto volta ao Estoque como Novo ou Salvado';
const MSG='Finalizado: a situação do pedido passa para Resolvido.';
const SEM_RESPOSTA='Pode ter sido gravado: repita o MESMO envio para conferir (nada é lançado duas vezes).';
const EU_PEDIDOS={id:'u-pi',name:'operador pi',role:'user',status:'active',permissions:{controle_estoque:{view:true,edit:true},erp_pedidos:{view:true}},stock_tags:['pi'],erp:false,erp_movimentacao:false,erp_produtos:false,erp_pedidos:true,colunas:{}};

async function setup(opts={}){
 const address='http://127.0.0.1:8765/erp?embed=1#orders/store';
 const dom=new JSDOM(opts.portao?html.replace('<body>','<body data-erp-portao="1" class="embedded">'):html,{url:address,runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,d=w.document,f=fake({manutencao:MANUTENCAO_M695,...opts});opts.prepara?.(f);
 w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};w.scrollTo=()=>{};
 const st=d.createElement('style');st.textContent=realCss;d.head.append(st);
 w.fetch=(url,options)=>f.handle(url,options);
 w.eval(code);
 await settle();
 const e={dom,w,d,f};
 e.calls=(p,m)=>f.calls.filter(c=>c.path===p&&(!m||c.method===m));
 e.posts=id=>e.calls(`${ROTA}/${id}/finalizar`,'POST');
 e.entrar=async()=>{d.querySelector('[data-pv-subaba="manutencao"]').click();await settle();};
 e.headers=()=>[...d.querySelectorAll('table[data-pm-grid] thead th:not(.pv-resto):not(.pv-pick)')].map(th=>th.textContent.trim());
 e.row=id=>d.querySelector(`tr[data-pm-linha="${id}"]`);
 e.cell=(id,label)=>{const i=e.headers().indexOf(label);assert.ok(i>=0,'coluna à vista: '+label);return [...e.row(id).querySelectorAll('td:not(.pv-pick):not(.pv-resto)')][i];};
 e.texto=(id,label)=>e.cell(id,label).textContent.trim();
 e.css=el=>w.getComputedStyle(el);
 e.notice=()=>d.getElementById('notice').textContent;
 e.botao=id=>d.querySelector(`[data-pm-finalizar="${id}"]`);
 e.janela=()=>d.getElementById('pm-fin');
 e.abrir=async id=>{e.botao(id).click();await settle();return e.janela();};
 e.q=sel=>e.janela()?.querySelector(sel);
 e.qa=sel=>[...(e.janela()?.querySelectorAll(sel)||[])];
 e.cond=v=>e.q(`[data-pm-fin-cond][value="${v}"]`);
 e.arm=v=>e.q(`[data-pm-fin-arm][value="${v}"]`);
 // Nenhum código com a tag de envio na janela (texto e dicas).
 e.semTag=()=>{const j=e.janela();const t=j.textContent+[...j.querySelectorAll('[title]')].map(x=>x.getAttribute('title')).join(' ');return !/\b[a-z]+\d+\.(cd|ci|dv|pi|ra|sp)\b/i.test(t);};
 e.ir=()=>e.q('[data-pm-fin-ir]');
 e.volta=()=>e.q('[data-pm-fin-volta]').textContent.trim();
 e.erro=()=>{const b=e.q('.p2-dialog-error');return b&&!b.hidden?b.textContent:'';};
 e.change=async(el,checked)=>{if(checked!==undefined)el.checked=checked;el.dispatchEvent(new w.Event('change',{bubbles:true}));await settle(2);};
 e.type=async(el,value)=>{el.focus();el.value=value;el.dispatchEvent(new w.Event('input',{bubbles:true}));await settle(2);};
 e.key=(el,key)=>el.dispatchEvent(new w.KeyboardEvent('keydown',{key,bubbles:true,cancelable:true}));
 e.fundo=()=>{const j=e.janela();j.dispatchEvent(new w.MouseEvent('mousedown',{bubbles:true}));j.dispatchEvent(new w.MouseEvent('click',{bubbles:true}));};
 return e;
}

test('M-695: Finalizado is the last column — pending shows a 24px white "Finalizar" button with the hint; finalized shows dd/mm/aaaa with the summary as hint (none without it); no button without pode_finalizar, without write access and in consulta',async()=>{
 const e=await setup(),d=e.d;await e.entrar();
 assert.equal(e.headers().at(-1),'Finalizado');
 const b=e.botao('m1');
 assert.ok(b,'o botão na linha pendente');assert.equal(b.closest('td'),e.cell('m1','Finalizado'));
 assert.deepEqual([b.textContent,b.getAttribute('title'),b.type],['Finalizar',DICA,'button']);
 assert.deepEqual([e.css(b).height,e.css(b).backgroundColor],['24px','rgb(255, 255, 255)']);
 for(const id of ['m3','m4','m6','m7','m8'])assert.ok(e.botao(id),id);
 // Finalizado: a data; a dica é o resumo (sem resumo, sem dica).
 assert.deepEqual([e.texto('m2','Finalizado'),e.cell('m2','Finalizado').getAttribute('title')],['09/12/2026','Resolvido em 09/12/2026. dg023 voltou Novo ao armazém sp']);
 assert.deepEqual([e.texto('m5','Finalizado'),e.cell('m5','Finalizado').getAttribute('title')],['03/12/2026',null]);
 assert.equal(e.botao('m2'),null);assert.equal(e.botao('m5'),null);
 // Pendente sem pode_finalizar (a entrada em conferência): "—", sem botão.
 const c=await setup({manutencao:MANUTENCAO_M695.map(i=>i.id==='m1'?{...i,pode_finalizar:false,estoque_status:'conferindo'}:i)});await c.entrar();
 assert.equal(c.botao('m1'),null);assert.equal(c.texto('m1','Finalizado'),'—');
 // Quem não grava (pode_editar false): sem botão.
 const s=await setup({podeEditar:false});await s.entrar();
 assert.equal(s.d.querySelector('[data-pm-finalizar]'),null);assert.equal(s.texto('m1','Finalizado'),'—');
 // Modo consulta: sem botão, a data continua.
 const resposta=(status,data)=>({ok:status<400,status,headers:{get:()=>null},json:async()=>JSON.parse(JSON.stringify(data))});
 const rotas=({u,f})=>u.pathname==='/api/auth/me'?resposta(200,f.me):u.pathname==='/api/pedidos-consulta/lista'?resposta(200,{items:[],total:0,offset:0,limit:50,situations:{},opcoes:{plataformas:[],contas:[],equipes:[]}}):null;
 const q=await setup({portao:true,rotas,podeEditar:false,prepara:f=>{f.me=EU_PEDIDOS;}});
 await settle(12);await q.entrar();
 assert.ok(q.d.querySelector('[data-pv-manutencao].pv-consulta'));
 assert.equal(q.d.querySelector('[data-pm-finalizar]'),null);
 assert.deepEqual([q.texto('m1','Finalizado'),q.texto('m2','Finalizado')],['—','09/12/2026']);
 assert.equal(q.f.calls.filter(x=>x.path.endsWith('/finalizar')).length,0);
 void d;
});

test('M-695: the window "Finalizar manutenção" — × and "Pedido N", ONE line Produto · Código · Quantidade · Condição · Volta para, the other pieces; Novo | Salvado 16px single required choice ("Escolha a condição"); Finalizar only with a condition; ×, Cancelar, Esc and the backdrop close without saving',async()=>{
 const e=await setup(),d=e.d;await e.entrar();
 const j=await e.abrir('m1');
 assert.ok(j,'a janela abriu');
 assert.deepEqual(e.calls(`${ROTA}/m1/finalizar`).map(c=>c.method),['GET'],'a prévia é lida ao abrir; nada é gravado');
 assert.equal(j.querySelector('h2').textContent,'Finalizar manutenção');
 assert.equal(j.getAttribute('aria-label'),'Finalizar manutenção');
 const x=e.q('[data-pm-fin-fechar]');assert.deepEqual([x.textContent,x.getAttribute('aria-label')],['×','Fechar']);
 assert.equal(e.q('.pm-fin-pedido').textContent,'Pedido 2000018509205724');
 // A linha única (a peça do lançamento, sem dividir kit).
 assert.deepEqual(e.qa('.pm-fin-tabela thead th').map(th=>th.textContent),['Produto','Código','Quantidade','Condição','Volta para']);
 assert.equal(e.qa('.pm-fin-tabela tbody tr').length,1);
 const celulas=()=>e.qa('.pm-fin-tabela tbody td');
 assert.deepEqual(celulas().slice(0,3).map(td=>td.textContent),['Uranyx F105 12.64 - Preto','dg010','1']);
 assert.equal(e.q('[data-pm-fin-outras]').textContent,'Outras peças do pedido, já lançadas na Devolução: a001 Novo.');
 assert.equal(e.q('[data-pm-fin-valor]'),null,'com valor, sem o aviso');
 // Caixinhas Novo | Salvado (16px, nenhuma marcada): sem condição, "Escolha a condição" e o Finalizar desligado.
 const caixas=e.qa('[data-pm-fin-cond]');
 assert.deepEqual(caixas.map(c=>[c.value,c.type,c.checked,c.disabled]),[['Novo','checkbox',false,false],['Salvado','checkbox',false,false]]);
 assert.deepEqual([e.css(caixas[0]).width,e.css(caixas[0]).height],['16px','16px']);
 assert.equal(e.q('select'),null,'nunca seletor com seta');
 assert.equal(e.volta(),'Escolha a condição');
 assert.equal(e.ir().disabled,true);assert.equal(e.ir().textContent,'Finalizar');
 assert.deepEqual([e.css(e.ir()).height,e.css(e.q('[data-pm-fin-cancelar]')).height],['28px','28px']);
 // Novo (um armazém só): o texto do armazém de origem, sem caixinhas de armazém; liga o Finalizar.
 await e.change(e.cond('Novo'),true);
 assert.equal(e.volta(),'Armazém pi · Entrada de 1 unidade, no armazém de origem');
 assert.equal(e.qa('[data-pm-fin-arm]').length,0);assert.equal(e.ir().disabled,false);
 assert.ok(e.semTag(),'o código sem a tag; o armazém à parte');
 assert.equal(d.activeElement,e.cond('Novo'),'o foco fica na caixinha');
 // Salvado: escolha única (o Novo sai); o texto do z que nasce.
 await e.change(e.cond('Salvado'),true);
 assert.deepEqual(e.qa('[data-pm-fin-cond]').map(c=>c.checked),[false,true]);
 assert.equal(e.volta(),'Cria o z2840 · Produto com a mesma Descrição, Condição Salvado, sem kits. Entrada de 1 unidade');
 assert.equal(e.ir().disabled,false);
 // Desmarcar: sem condição de novo.
 await e.change(e.cond('Salvado'),false);
 assert.equal(e.volta(),'Escolha a condição');assert.equal(e.ir().disabled,true);
 // × fecha sem gravar; o foco volta ao botão da linha.
 await e.change(e.cond('Novo'),true);
 x.click();await settle();
 assert.equal(e.janela(),null);assert.equal(d.activeElement,e.botao('m1'));
 // Cancelar, Esc e o fundo também.
 await e.abrir('m1');e.q('[data-pm-fin-cancelar]').click();await settle();assert.equal(e.janela(),null);
 await e.abrir('m1');e.key(e.cond('Novo'),'Escape');await settle();assert.equal(e.janela(),null);
 await e.abrir('m1');e.fundo();await settle();assert.equal(e.janela(),null);
 // Clicar dentro da janela não fecha.
 await e.abrir('m1');e.q('.pm-fin-tabela').click();await settle();assert.ok(e.janela());
 assert.equal(e.posts('m1').length,0,'nada foi gravado');
 assert.equal(e.texto('m1','Finalizado'),'Finalizar');
});

test('M-695: Novo in several armazéns — 16px caixinhas with the armazém name ("ci", never a select, never the code with the tag) and the origin marked; another one says "…fora do armazém de origem (ci)"; none turns Finalizar off; Finalizar sends that armazém (not a code), closes, shows the final notice + summary and the date in the cell (the button does not come back)',async()=>{
 const e=await setup(),d=e.d;await e.entrar();
 await e.abrir('m6');
 assert.equal(e.q('.pm-fin-pedido').textContent,'Pedido 587417757030843409');
 await e.change(e.cond('Novo'),true);
 const arms=()=>e.qa('[data-pm-fin-arm]').map(c=>[c.value,c.checked]);
 assert.deepEqual(arms(),[['.ci',true],['.pi',false],['.sp',false]],'a origem marcada');
 assert.deepEqual(e.qa('[data-pm-fin-arm]').map(c=>c.closest('label').textContent),['ci origem','pi','sp']);
 assert.deepEqual(e.qa('[data-pm-fin-arm]').map(c=>c.closest('label').getAttribute('title')),[null,null,null],'sem o código com a tag na dica');
 assert.deepEqual([e.css(e.arm('.pi')).width,e.css(e.arm('.pi')).height,e.arm('.pi').type],['16px','16px','checkbox']);
 assert.equal(e.q('select'),null,'nunca seletor com seta');
 assert.equal(e.qa('.pm-fin-tabela tbody td')[1].textContent,'dg107');
 assert.equal(e.q('[data-pm-fin-texto]').textContent,'Armazém ci · Entrada de 1 unidade, no armazém de origem');
 assert.ok(e.semTag());
 await e.change(e.arm('.sp'),true);
 assert.deepEqual(arms(),[['.ci',false],['.pi',false],['.sp',true]],'escolha única');
 assert.equal(e.q('[data-pm-fin-texto]').textContent,'Armazém sp · Entrada de 1 unidade, fora do armazém de origem (ci)');
 assert.equal(e.ir().disabled,false);
 // Nenhuma: o Finalizar desliga.
 await e.change(e.arm('.sp'),false);
 assert.deepEqual(arms().map(([,v])=>v),[false,false,false]);assert.equal(e.ir().disabled,true);
 assert.equal(e.q('[data-pm-fin-texto]').textContent,'Escolha o armazém');
 await e.change(e.arm('.pi'),true);
 e.ir().click();await settle();
 const [post]=e.posts('m6');
 assert.deepEqual(post.body,{condicao:'Novo',armazem:'.pi',campos:{}});
 assert.match(post.headers['Idempotency-Key'],/^[0-9a-f-]{8,100}$/);
 // Fechou; o aviso final com o resumo; a data na célula (dica: o resumo); o botão não volta.
 assert.equal(e.janela(),null);
 assert.equal(e.notice(),`${MSG} Resolvido em 10/12/2026. dg107 voltou Novo ao armazém pi.`);
 assert.ok(!d.getElementById('notice').classList.contains('error'));
 assert.deepEqual([e.texto('m6','Finalizado'),e.cell('m6','Finalizado').getAttribute('title')],['10/12/2026','Resolvido em 10/12/2026. dg107 voltou Novo ao armazém pi']);
 assert.equal(e.botao('m6'),null);
 // Uma leitura antiga da lista (de antes do Finalizar) não traz o botão de volta.
 e.f.manutencaoResp=[200,{itens:MANUTENCAO_M695,tecnicos:[],servicos:[],estoque_lido:true,pode_editar:true}];
 d.querySelector('[data-pm-atualizar]').click();await settle();
 assert.equal(e.botao('m6'),null);assert.equal(e.texto('m6','Finalizado'),'10/12/2026');
});

test('M-695: the mala without tag excluída (reabilita o próprio produto: Novo sends armazem "") and the empty value warning that does not block; Salvado asks the missing fields (list as single-choice caixinhas, text as field) and only finalizes with all answered; 422 faltam_campos shows the message and the new field, keeping the answers',async()=>{
 const e=await setup();await e.entrar();
 await e.abrir('m3');
 assert.equal(e.q('[data-pm-fin-valor]').textContent,'Valor do conserto vazio: o Reembolso fica sem valor até alguém digitar.');
 assert.equal(e.q('[data-pm-fin-outras]'),null,'sem outras peças, sem a linha');
 assert.deepEqual(e.qa('.pm-fin-tabela tbody td').slice(0,3).map(td=>td.textContent),['Mala Lisa M2 tamanho 20 - Cinza Escuro (DT - DTLG014 - DT14)','b030.18','1']);
 await e.change(e.cond('Novo'),true);
 assert.equal(e.volta(),'Reabilita o b030.18, que foi excluído, e dá entrada de 1 unidade');
 assert.equal(e.ir().disabled,false,'o valor vazio não impede');
 assert.equal(e.qa('[data-pm-fin-arm]').length,0,'um armazém só: sem caixinhas');
 // Salvado: Cor (caixinhas) e NCM (campo) faltam; o Finalizar só com os dois.
 await e.change(e.cond('Salvado'),true);
 assert.equal(e.q('[data-pm-fin-faltam] .pm-fin-nota').textContent,'Para criar o z2840, falta preencher:');
 const cores=()=>e.qa('[data-pm-fin-opcao="cor"]').map(c=>[c.value,c.closest('label').textContent,c.checked]);
 assert.deepEqual(cores(),[['cor-1','Cinza Escuro',false],['cor-2','Preto',false]]);
 assert.equal(e.css(e.q('[data-pm-fin-opcao="cor"]')).width,'16px');
 const ncm=()=>e.q('[data-pm-fin-campo="ncm"]');
 assert.equal(ncm().closest('label').querySelector('span').textContent,'NCM');
 assert.equal(e.ir().disabled,true);
 await e.change(e.q('[data-pm-fin-opcao="cor"][value="cor-2"]'),true);
 await e.change(e.q('[data-pm-fin-opcao="cor"][value="cor-1"]'),true);
 assert.deepEqual(cores().map(([v,,c])=>[v,c]),[['cor-1',true],['cor-2',false]],'escolha única');
 assert.equal(e.ir().disabled,true);
 await e.type(ncm(),'8517.13.00');
 assert.equal(e.ir().disabled,false);assert.equal(e.d.activeElement,ncm(),'digitar não tira o foco');
 // O servidor pede mais um campo: a mensagem, o campo novo, as respostas ficam.
 e.f.finalizarResp=[422,{detail:{code:'faltam_campos',message:'Falta preencher: DUIMP padrão.',faltam:[{campo:'duimp_padrao',rotulo:'DUIMP padrão',tipo:'texto',opcoes:[]}]}}];
 e.ir().click();await settle();
 assert.equal(e.erro(),'Falta preencher: DUIMP padrão.');
 assert.ok(e.janela(),'a janela fica');
 assert.deepEqual(e.posts('m3').at(-1).body,{condicao:'Salvado',armazem:null,campos:{cor:'cor-1',ncm:'8517.13.00'}});
 assert.ok(e.q('[data-pm-fin-campo="duimp_padrao"]'));assert.equal(ncm().value,'8517.13.00');
 assert.deepEqual(cores().map(([v,,c])=>[v,c]),[['cor-1',true],['cor-2',false]]);
 assert.equal(e.ir().disabled,true);
 e.f.finalizarResp=null;
 await e.type(e.q('[data-pm-fin-campo="duimp_padrao"]'),'  DUIMP 25BR0001  ');
 e.ir().click();await settle();
 assert.deepEqual(e.posts('m3').at(-1).body,{condicao:'Salvado',armazem:null,campos:{cor:'cor-1',ncm:'8517.13.00',duimp_padrao:'DUIMP 25BR0001'}});
 assert.equal(e.janela(),null);
 assert.equal(e.notice(),`${MSG} Resolvido em 10/12/2026. z2840 voltou Salvado (cadastro criado).`);
 assert.deepEqual([e.texto('m3','Finalizado'),e.cell('m3','Finalizado').getAttribute('title')],['10/12/2026','Resolvido em 10/12/2026. z2840 voltou Salvado (cadastro criado)']);
});

test('M-695: without registry, already z and no active armazém — Novo off with the reason ("…: só pode voltar como Salvado." / "Nenhum armazém ativo para este produto: finalize como Salvado."); Salvado voltar and criar_mesmo_codigo texts; Quantidade 2; the other pieces with their condition',async()=>{
 const e=await setup();await e.entrar();
 await e.abrir('m4');
 assert.deepEqual([e.cond('Novo').disabled,e.cond('Novo').closest('label').getAttribute('title'),e.cond('Salvado').disabled],[true,'Sem cadastro no Estoque',false]);
 assert.equal(e.q('[data-pm-fin-motivo]').textContent,'Sem cadastro no Estoque: só pode voltar como Salvado.');
 assert.equal(e.q('[data-pm-fin-outras]').textContent,'Outras peças do pedido, já lançadas na Devolução: a001 Extraviado, a076 Novo.');
 assert.ok(e.semTag());
 assert.equal(e.q('[data-pm-fin-valor]').textContent,'Valor do conserto vazio: o Reembolso fica sem valor até alguém digitar.');
 assert.equal(e.qa('.pm-fin-tabela tbody td')[1].textContent,'dg1017');
 e.q('[data-pm-fin-cancelar]').click();await settle();
 await e.abrir('m7');
 assert.deepEqual([e.cond('Novo').disabled,e.q('[data-pm-fin-motivo]').textContent],[true,'Produto já é salvado: só pode voltar como Salvado.']);
 await e.change(e.cond('Salvado'),true);
 // A frase do PREVIAS.m7 do dublê; a do servidor ("sem código novo") está no teste do próprio z, logo abaixo.
 assert.equal(e.volta(),'Volta ao z0399, sem número novo · Entrada de 1 unidade');
 assert.equal(e.q('[data-pm-fin-faltam]'),null);assert.equal(e.ir().disabled,false);
 e.q('[data-pm-fin-cancelar]').click();await settle();
 await e.abrir('m8');
 assert.deepEqual(e.qa('.pm-fin-tabela tbody td').slice(0,3).map(td=>td.textContent),['Uranyx F105 salvado','z0391','2']);
 await e.change(e.cond('Salvado'),true);
 assert.equal(e.volta(),'Cria o cadastro do z0391 com o próprio código · Condição Salvado, sem kits. Entrada de 2 unidades');
 e.ir().click();await settle();
 assert.deepEqual(e.posts('m8')[0].body,{condicao:'Salvado',armazem:null,campos:{}});
 assert.equal(e.texto('m8','Finalizado'),'10/12/2026');
 assert.equal(e.cell('m8','Finalizado').getAttribute('title'),'Resolvido em 10/12/2026. z0391 voltou Salvado (cadastro criado)');
 // Nenhum armazém ativo do número (os registros com a tag excluídos/inativos nunca são reabilitados): o Novo desligado
 // com o aviso do DaVinci; o Salvado continua.
 const NENHUM='Nenhum armazém ativo para este produto: finalize como Salvado.';
 const n=await setup({prepara:x=>{x.previas.m1.novo={ligado:false,motivo:'Nenhum armazém ativo para este produto',aviso:NENHUM,armazens:[],escolha_unica:true,reabilita:false,texto:null};}});
 await n.entrar();await n.abrir('m1');
 assert.deepEqual([n.cond('Novo').disabled,n.cond('Salvado').disabled],[true,false]);
 assert.equal(n.q('[data-pm-fin-motivo]').textContent,NENHUM);
 assert.equal(n.qa('[data-pm-fin-arm]').length,0);assert.ok(n.semTag());
 await n.change(n.cond('Salvado'),true);assert.equal(n.ir().disabled,false);
});

// M-695 (10/12/2026): o Salvado de um lançamento cujo código JÁ é um z volta ao PRÓPRIO z (acao "voltar"), sem z novo.
// O "Volta para" é o texto que o servidor monta em PlanoSalvado.texto (apps/api/app/services/manutencao_finalizar.py:365,
// f"Volta ao {self.codigo}, sem código novo · Entrada de {n}"; unidades() na :168-169), lido da fonte aqui para o
// dublê não se afastar dele (o PREVIAS.m7 de pedidos2_dubles.cjs ainda traz a frase antiga, "sem número novo"; a
// prévia deste teste leva a do servidor). O Novo desligado: JA_SALVADO (:100) + ": só pode voltar como Salvado." (:261).
// O resumo: "… z0399 voltou Salvado", sem "(cadastro criado)" (:693; o pytest test_salvado_de_um_z_volta_ao_proprio_z).
// O z ainda sem a ficha no ERP local (:816-826, precisa_ficha) pergunta os campos; o título é "Para o z0399, falta
// preencher:" (static/pedidos2-manutencao.js:570), nunca "Para criar".
const VOLTA_Z0399='Volta ao z0399, sem código novo · Entrada de 1 unidade';
function voltaDoServidor(codigo,qtd){
 const fonte=fs.readFileSync(path.resolve(__dirname,'../app/services/manutencao_finalizar.py'),'utf8');
 const m=/^        return f"(Volta ao \{self\.codigo\}, [^"]*)"$/m.exec(fonte);
 assert.ok(m,'o texto do voltar em PlanoSalvado.texto (manutencao_finalizar.py)');
 assert.ok(fonte.includes('return "1 unidade" if n == 1 else f"{n} unidades"'),'unidades() em manutencao_finalizar.py');
 return m[1].replace('{self.codigo}',codigo).replace('{n}',qtd===1?'1 unidade':`${qtd} unidades`);
}

test('M-695: Salvado of an entry whose code is already a z goes back to its OWN z — "Volta para" is the server text "Volta ao z0399, sem código novo · Entrada de 1 unidade" (2 → "…Entrada de 2 unidades"), nothing asked, no "Cria o"; Finalizar sends Salvado without armazém and the summary has no "(cadastro criado)"; a z still missing fields asks under "Para o z0399, falta preencher:"',async()=>{
 assert.equal(voltaDoServidor('z0399',1),VOLTA_Z0399,'a frase é a do servidor');
 const e=await setup({prepara:x=>{x.previas.m7.salvado.texto=VOLTA_Z0399;}});await e.entrar();
 await e.abrir('m7');
 assert.equal(e.q('.pm-fin-pedido').textContent,'Pedido 2000015342626300');
 assert.deepEqual(e.qa('.pm-fin-tabela tbody td').slice(0,3).map(td=>td.textContent),['Uranyx A17 SALVADO','z0399','1']);
 assert.deepEqual([e.cond('Novo').disabled,e.cond('Novo').closest('label').getAttribute('title'),e.cond('Salvado').disabled],[true,'Produto já é salvado',false]);
 assert.equal(e.q('[data-pm-fin-motivo]').textContent,'Produto já é salvado: só pode voltar como Salvado.');
 assert.equal(e.volta(),'Escolha a condição');assert.equal(e.ir().disabled,true);
 await e.change(e.cond('Salvado'),true);
 assert.equal(e.volta(),VOLTA_Z0399);
 assert.equal(e.q('[data-pm-fin-faltam]'),null,'o z já existe: nada a perguntar');
 assert.ok(!e.janela().textContent.includes('Cria o'),'sem z novo');
 assert.ok(e.semTag());
 assert.equal(e.ir().disabled,false);
 e.ir().click();await settle();
 assert.deepEqual(e.posts('m7').map(p=>p.body),[{condicao:'Salvado',armazem:null,campos:{}}]);
 assert.equal(e.janela(),null);
 assert.equal(e.notice(),`${MSG} Resolvido em 10/12/2026. z0399 voltou Salvado.`);
 assert.deepEqual([e.texto('m7','Finalizado'),e.cell('m7','Finalizado').getAttribute('title')],['10/12/2026','Resolvido em 10/12/2026. z0399 voltou Salvado']);
 assert.equal(e.botao('m7'),null);
 // 2 unidades: o mesmo texto do servidor, no plural.
 const VOLTA_2=voltaDoServidor('z0399',2);
 assert.equal(VOLTA_2,'Volta ao z0399, sem código novo · Entrada de 2 unidades');
 const q=await setup({prepara:x=>{x.previas.m7.quantidade=2;x.previas.m7.salvado.texto=VOLTA_2;}});await q.entrar();
 await q.abrir('m7');await q.change(q.cond('Salvado'),true);
 assert.equal(q.qa('.pm-fin-tabela tbody td')[2].textContent,'2');
 assert.equal(q.volta(),'Volta ao z0399, sem código novo · Entrada de 2 unidades');
 // O z sem a ficha no ERP local: os campos que faltam vêm "Para o z0399" (é o próprio z, não um z criado).
 const NCM={campo:'ncm',rotulo:'NCM',tipo:'texto',opcoes:[]};
 const f=await setup({prepara:x=>{x.previas.m7.salvado={...x.previas.m7.salvado,texto:VOLTA_Z0399,faltam:[NCM]};}});await f.entrar();
 await f.abrir('m7');await f.change(f.cond('Salvado'),true);
 assert.equal(f.volta(),VOLTA_Z0399);
 assert.equal(f.q('[data-pm-fin-faltam] .pm-fin-nota').textContent,'Para o z0399, falta preencher:');
 assert.ok(!f.janela().textContent.includes('Para criar'));
 assert.equal(f.ir().disabled,true);
 await f.type(f.q('[data-pm-fin-campo="ncm"]'),'8517.13.00');
 assert.equal(f.ir().disabled,false);
 f.ir().click();await settle();
 assert.deepEqual(f.posts('m7').map(p=>p.body),[{condicao:'Salvado',armazem:null,campos:{ncm:'8517.13.00'}}]);
 assert.equal(f.janela(),null);
});

test('M-695: sending — "Finalizando…", a 2nd click does not send again, Esc/×/Cancelar/backdrop do not close while sending; no answer keeps the window with the message and the retry goes with the SAME Idempotency-Key; another window, another key',async()=>{
 const e=await setup(),d=e.d;await e.entrar();
 await e.abrir('m1');await e.change(e.cond('Novo'),true);
 const caminho=`${ROTA}/m1/finalizar`;
 e.f.hold(caminho);
 e.ir().click();await settle(3);e.ir().click();await settle(3);
 assert.equal(e.posts('m1').length,1,'um envio só');
 assert.deepEqual([e.ir().textContent,e.ir().disabled,e.janela().dataset.busy],['Finalizando…',true,'1']);
 assert.equal(e.q('[data-pm-fin-cancelar]').disabled,true);assert.equal(e.q('[data-pm-fin-fechar]').disabled,true);
 assert.ok(e.qa('[data-pm-fin-cond]').every(c=>c.disabled),'nada muda durante o envio');
 const esc=new e.w.KeyboardEvent('keydown',{key:'Escape',bubbles:true,cancelable:true});e.janela().dispatchEvent(esc);await settle(3);
 assert.ok(e.janela(),'Esc travado');assert.equal(esc.defaultPrevented,true);
 e.q('[data-pm-fin-fechar]').click();e.fundo();await settle(3);
 assert.ok(e.janela(),'× e fundo travados');
 e.f.release(caminho);await settle();
 assert.equal(e.janela(),null);assert.equal(e.posts('m1').length,1);
 assert.equal(e.notice(),`${MSG} Resolvido em 10/12/2026. dg010 voltou Novo ao armazém pi.`);
 assert.deepEqual(e.posts('m1')[0].body,{condicao:'Novo',armazem:'.pi',campos:{}});
 assert.equal(e.botao('m1'),null);
 // Sem resposta (503): a janela fica, com a frase de repetir; o reenvio vai com a MESMA chave.
 const r=await setup();await r.entrar();
 await r.abrir('m1');await r.change(r.cond('Novo'),true);
 r.f.finalizarResp=[503,{}];
 r.ir().click();await settle();
 assert.equal(r.erro(),SEM_RESPOSTA);assert.ok(r.janela());
 assert.deepEqual([r.ir().textContent,r.ir().disabled,r.janela().dataset.busy],['Finalizar',false,'']);
 r.f.finalizarResp=null;
 r.ir().click();await settle();
 const [um,dois]=r.posts('m1');
 assert.ok(um.headers['Idempotency-Key']);assert.equal(dois.headers['Idempotency-Key'],um.headers['Idempotency-Key'],'a mesma chave no reenvio');
 assert.equal(r.janela(),null);
 // A rede caiu: a mesma frase. Outra janela (fechou e abriu): outra chave.
 const n=await setup();await n.entrar();
 await n.abrir('m3');await n.change(n.cond('Novo'),true);
 assert.equal(n.ir().disabled,false,'o próprio produto (armazem "") liga o Finalizar');
 n.f.finalizarResp=()=>{throw new Error('rede');};
 n.ir().click();await settle();
 assert.equal(n.erro(),SEM_RESPOSTA);
 n.q('[data-pm-fin-cancelar]').click();await settle();
 n.f.finalizarResp=null;
 await n.abrir('m3');await n.change(n.cond('Novo'),true);n.ir().click();await settle();
 const [a,b]=n.posts('m3');
 assert.notEqual(b.headers['Idempotency-Key'],a.headers['Idempotency-Key'],'janela nova, chave nova');
 assert.deepEqual(b.body,{condicao:'Novo',armazem:'',campos:{}});
 assert.equal(n.janela(),null);assert.equal(n.cell('m3','Finalizado').getAttribute('title'),'Resolvido em 10/12/2026. b030.18 voltou Novo ao armazém cd');
 void d;
});

test('M-695: refusals 409/422 show the server message in the window (ja_finalizado reads the list again); the final notice is the server one when the order does not go to Resolvido; an already finalized entry shows the summary without Finalizar; the preview that fails shows the message and "Tentar de novo"',async()=>{
 const e=await setup();await e.entrar();
 await e.abrir('m1');await e.change(e.cond('Novo'),true);
 e.f.finalizarResp=[409,{detail:{code:'estoque_conferindo',message:'A entrada deste lançamento ainda está em conferência: espere e atualize.'}}];
 e.ir().click();await settle();
 assert.equal(e.erro(),'A entrada deste lançamento ainda está em conferência: espere e atualize.');
 assert.ok(e.janela());assert.equal(e.ir().disabled,false);
 e.f.finalizarResp=[422,{detail:{code:'novo_indisponivel',message:'Sem cadastro no Estoque: só pode voltar como Salvado.'}}];
 e.ir().click();await settle();
 assert.equal(e.erro(),'Sem cadastro no Estoque: só pode voltar como Salvado.');
 const leituras=e.calls(ROTA,'GET').length;
 e.f.finalizarResp=[409,{detail:{code:'ja_finalizado',message:'Este lançamento já foi finalizado em 10/12/2026.'}}];
 e.ir().click();await settle();
 assert.equal(e.erro(),'Este lançamento já foi finalizado em 10/12/2026.');
 assert.equal(e.calls(ROTA,'GET').length,leituras+1,'a lista é lida de novo');
 e.q('[data-pm-fin-fechar]').click();await settle();
 // O recálculo não deu Resolvido: o aviso é o do servidor (qual peça ainda falta).
 e.f.finalizarResp=({body})=>[200,{id:'m6',finalizado:'2026-12-10',condicao:body.condicao,codigo:'dg107',armazem:'ci',estoque_status:'ok',resumo:'Resolvido em 10/12/2026. dg107 voltou Novo ao armazém ci',situacao:'Manutenção',mensagem:'Finalizado. A situação do pedido não passa para Resolvido: ainda pendente a001 (em Manutenção).'}];
 await e.abrir('m6');await e.change(e.cond('Novo'),true);e.ir().click();await settle();
 assert.equal(e.notice(),'Finalizado. A situação do pedido não passa para Resolvido: ainda pendente a001 (em Manutenção). Resolvido em 10/12/2026. dg107 voltou Novo ao armazém ci.');
 // A entrada no Estoque falhou: o aviso em vermelho (a Devolução tem o "Tentar de novo").
 e.f.finalizarResp=({body})=>[200,{id:'m7',finalizado:'2026-12-10',condicao:body.condicao,codigo:'z0399',estoque_status:'falhou',resumo:'Resolvido em 10/12/2026. z0399 voltou Salvado',situacao:'Resolvido',mensagem:'Finalizado, mas a entrada no Estoque falhou: use o Tentar de novo da Devolução.'}];
 await e.abrir('m7');await e.change(e.cond('Salvado'),true);e.ir().click();await settle();
 assert.ok(e.d.getElementById('notice').classList.contains('error'));
 assert.match(e.notice(),/^Finalizado, mas a entrada no Estoque falhou/);
 // Resolvido e data só no fim: com a entrada ainda conferindo, a célula fica "—" com a dica do DaVinci e sem botão.
 e.f.finalizarResp=({body})=>[200,{id:'m8',finalizado:null,condicao:body.condicao,codigo:'z0391',estoque_status:'conferindo',resumo:'Finalizado em 10/12/2026. A entrada no estoque está sendo conferida.',situacao:'Manutenção',mensagem:'Finalizado. A entrada no estoque está sendo conferida (até 10 min); a situação do pedido muda depois.'}];
 await e.abrir('m8');await e.change(e.cond('Salvado'),true);e.ir().click();await settle();
 assert.ok(!e.d.getElementById('notice').classList.contains('error'));
 assert.equal(e.notice(),'Finalizado. A entrada no estoque está sendo conferida (até 10 min); a situação do pedido muda depois. Finalizado em 10/12/2026. A entrada no estoque está sendo conferida.');
 assert.deepEqual([e.texto('m8','Finalizado'),e.cell('m8','Finalizado').getAttribute('title')],['—','Finalizado em 10/12/2026. A entrada no estoque está sendo conferida.']);
 assert.equal(e.botao('m8'),null);
 // O número do marketplace no "Pedido N" (o da coluna), mesmo quando o DaVinci manda os dois; o aviso do z que o
 // DaVinci não montou agora (o ERP fora do ar) não trava o Finalizar.
 const m=await setup({prepara:x=>{Object.assign(x.previas.m1,{pedido:'313500',pedido_marketplace:'2000018509205724'});x.previas.m1.salvado={...x.previas.m1.salvado,erro:'ERP fora do ar, tente de novo em instantes.'};}});
 await m.entrar();await m.abrir('m1');
 assert.equal(m.q('.pm-fin-pedido').textContent,'Pedido 2000018509205724');
 assert.equal(m.q('[data-pm-fin-salvado-erro]'),null);
 await m.change(m.cond('Salvado'),true);
 assert.equal(m.q('[data-pm-fin-salvado-erro]').textContent,'ERP fora do ar, tente de novo em instantes.');
 assert.equal(m.ir().disabled,false);
 // Já finalizado (outra aba): o resumo, nada para escolher, sem Finalizar; a lista é lida de novo (a data na linha).
 const f=await setup({prepara:x=>{x.previas.m1.finalizado={em:'2026-12-09',condicao:'Novo',codigo:'dg010',armazem:'pi',resumo:'Resolvido em 09/12/2026. dg010 voltou Novo ao armazém pi'};}});
 await f.entrar();
 Object.assign(f.f.manutencao.find(i=>i.id==='m1'),{finalizado:'2026-12-09',finalizado_resumo:'Resolvido em 09/12/2026. dg010 voltou Novo ao armazém pi',pode_finalizar:false,estoque_status:'ok'});
 await f.abrir('m1');
 assert.equal(f.q('[data-pm-fin-feito]').textContent,'Já finalizado em 09/12/2026: Resolvido em 09/12/2026. dg010 voltou Novo ao armazém pi.');
 assert.ok(f.semTag());
 assert.ok(f.qa('[data-pm-fin-cond]').every(c=>c.disabled));assert.equal(f.cond('Novo').checked,true);
 assert.equal(f.ir().disabled,true);
 f.q('[data-pm-fin-cancelar]').click();await settle();
 assert.equal(f.calls(ROTA,'GET').length,2,'a lista foi lida de novo');
 assert.equal(f.texto('m1','Finalizado'),'09/12/2026');assert.equal(f.botao('m1'),null);
 // A prévia não veio: a mensagem e o "Tentar de novo" (lê de novo).
 const p=await setup({prepara:x=>{x.previaResp=[404,{detail:{code:'lancamento_nao_encontrado',message:'Lançamento não encontrado: atualize a lista.'}}];}});
 await p.entrar();await p.abrir('m1');
 assert.equal(p.erro(),'Lançamento não encontrado: atualize a lista.');
 assert.equal(p.ir().disabled,true);assert.equal(p.qa('[data-pm-fin-cond]').length,0);
 p.f.previaResp=null;p.q('[data-pm-fin-tentar]').click();await settle();
 assert.equal(p.calls(`${ROTA}/m1/finalizar`,'GET').length,2);
 assert.equal(p.erro(),'');assert.equal(p.qa('[data-pm-fin-cond]').length,2);
});

test('M-695 (revisão): the Estoque could not be read (estoque_lido=false) — a temporary error with "Tentar de novo", NOT "só pode voltar como Salvado": Novo and Salvado both off and Finalizar off; the retry that reads the Estoque turns them back on',async()=>{
 const FORA='Não foi possível ler o Estoque agora: tente de novo em instantes.';
 const e=await setup({prepara:x=>{Object.assign(x.previas.m1,{estoque_lido:false,novo:{ligado:false,motivo:'Não foi possível ler o Estoque agora.',armazens:[],escolha_unica:true,reabilita:false,texto:null}});}});
 await e.entrar();await e.abrir('m1');
 assert.equal(e.q('[data-pm-fin-estoque-fora]').textContent.replace(/\s+/g,' ').trim(),`${FORA} Tentar de novo`);
 assert.equal(e.q('[data-pm-fin-motivo]'),null,'não diz "só pode voltar como Salvado"');
 assert.ok(!e.janela().textContent.includes('só pode voltar como Salvado'));
 assert.deepEqual([e.cond('Novo').disabled,e.cond('Salvado').disabled],[true,true]);
 assert.deepEqual([e.cond('Novo').closest('label').getAttribute('title'),e.cond('Salvado').closest('label').getAttribute('title')],[FORA,FORA]);
 // Forçar a caixinha (o disabled tirado à mão) não liga o Finalizar: sem a leitura do Estoque nada é enviado.
 e.cond('Salvado').disabled=false;await e.change(e.cond('Salvado'),true);
 assert.equal(e.ir().disabled,true);e.ir().click();await settle();
 assert.equal(e.posts('m1').length,0);
 // Tentar de novo: a prévia é lida de novo; com o Estoque lido, as condições voltam.
 Object.assign(e.f.previas.m1,{estoque_lido:true,novo:{ligado:true,motivo:null,aviso:null,armazens:[{armazem:'.pi',nome:'pi',origem:true,ativo:true,texto:'Armazém pi · Entrada de 1 unidade, no armazém de origem'}],escolha_unica:true,reabilita:false,texto:'Armazém pi · Entrada de 1 unidade, no armazém de origem'}});
 e.q('[data-pm-fin-estoque-fora] [data-pm-fin-tentar]').click();await settle();
 assert.equal(e.calls(`${ROTA}/m1/finalizar`,'GET').length,2);
 assert.equal(e.q('[data-pm-fin-estoque-fora]'),null);
 assert.deepEqual([e.cond('Novo').disabled,e.cond('Salvado').disabled],[false,false]);
 await e.change(e.cond('Novo'),true);assert.equal(e.ir().disabled,false);
 // O DaVinci recusou por o Estoque ter caído entre a prévia e o envio: a mensagem dele na janela.
 e.f.finalizarResp=[503,{detail:{code:'estoque_fora',message:FORA}}];
 e.ir().click();await settle();
 assert.equal(e.erro(),FORA);assert.ok(e.janela());
});
