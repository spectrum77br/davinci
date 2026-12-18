-- A verdade do dia, para o validador comparar com o que os agentes disseram.
-- SÓ LEITURA. Roda do MacBook, assim:
--   ssh davinci-prod "docker exec -i pg18 psql -U pguser -d davinci -At -F' | '" < validacao/verdade.sql
-- Marcas: uranyx e charlots (no DaVinci a charlots tem o slug "poofy").
-- "Hoje" é o dia de Brasília. Para olhar outro dia, tire o "--" da linha do validador.dia.
-- Não há dado de cliente aqui: são vídeos, contas das marcas e números das postagens.
set search_path=davinci;
set statement_timeout='90s';
set default_transaction_read_only=on;
set validador.dia='';
-- set validador.dia='2026-12-18';

\echo ### 0. dia e hora desta leitura (Brasília)
select coalesce(nullif(current_setting('validador.dia', true), '')::date, (now() at time zone 'America/Sao_Paulo')::date) dia_conferido,
       to_char(now() at time zone 'America/Sao_Paulo', 'DD/MM/YYYY HH24:MI') lido_em;

\echo ### 1. pendentes com vídeo (sem decisão), por marca, equipe e tipo
\echo ### marca | equipe | tipo | linhas | sem código de produto | mais novo (dias) | mais antigo (dias)
select m.nome, coalesce(nullif(c.equipe,''),'casa'), c.tipo_conteudo, count(*),
       count(*) filter (where coalesce(c.sku,'')=''),
       round(min(extract(epoch from now()-v.enviado)/86400)::numeric, 1),
       round(max(extract(epoch from now()-v.enviado)/86400)::numeric, 1)
from marketing_creatives c
join marcas m on m.id=c.marca_id
join lateral (select max(f.created_at) enviado from marketing_creative_files f
              where f.creative_id=c.id and f.file_rel is not null and f.file_mime ilike 'video/%') v on v.enviado is not null
where c.aprovado is null and m.slug in ('uranyx','poofy')
group by 1,2,3 order by 1, 4 desc;

\echo ### 2. candidatos do plantão: os 12 pendentes mais novos de cada marca (o arquivo fica em /opt/davinci/data/uploads/<arquivo>)
\echo ### marca | id do criativo | equipe | tipo | código | segundos | MB | dias esperando | famoso ficção IA | IA declarada | arquivo | título do roteiro
with pend as (
  select m.nome marca, c.id, coalesce(nullif(c.equipe,''),'casa') equipe, c.tipo_conteudo, c.sku, c.roteiro_id, c.modelo,
         f.file_rel, f.file_size, f.duracao_s, f.ia_modelo, f.created_at enviado,
         row_number() over (partition by c.id order by f.created_at desc) versao
  from marketing_creatives c
  join marcas m on m.id=c.marca_id
  join marketing_creative_files f on f.creative_id=c.id and f.file_rel is not null and f.file_mime ilike 'video/%'
  where c.aprovado is null and m.slug in ('uranyx','poofy')),
ult as (select *, row_number() over (partition by marca order by enviado desc) pos from pend where versao=1)
select u.marca, u.id, u.equipe, u.tipo_conteudo, coalesce(nullif(u.sku,''),'(sem código)'), round(u.duracao_s),
       round(u.file_size/1048576.0, 1), round((extract(epoch from now()-u.enviado)/86400)::numeric, 1),
       case when exists (select 1 from marketing_roteiro_personagens rp join marketing_personagens p on p.id=rp.personagem_id
                         where rp.roteiro_id=u.roteiro_id and p.nome ilike '%ficç%') then 'SIM' else 'não' end,
       coalesce(nullif(u.ia_modelo,''),'(não declarada)'), u.file_rel,
       replace(left(coalesce(r.titulo, u.modelo, ''), 90), E'\n', ' ')
from ult u left join marketing_roteiros r on r.id=u.roteiro_id
where u.pos<=12 order by u.marca, u.pos;

\echo ### 3. o que PESSOA aprovou no dia e a que horas (a hora é a do envio ao MEGA, feito no clique de aprovar)
\echo ### marca | hora | id do criativo | equipe | tipo | código | segundos | dias que esperou | arquivo | título do roteiro
with d as (select coalesce(nullif(current_setting('validador.dia', true), '')::date, (now() at time zone 'America/Sao_Paulo')::date) dia)
select m.nome, to_char(c.pushed_at at time zone 'America/Sao_Paulo','HH24:MI'), c.id, coalesce(nullif(c.equipe,''),'casa'), c.tipo_conteudo, c.sku,
       round(v.duracao_s), round((extract(epoch from c.pushed_at-v.created_at)/86400)::numeric, 1), v.file_rel,
       replace(left(coalesce(r.titulo, c.modelo, ''), 90), E'\n', ' ')
from marketing_creatives c
join d on true
join marcas m on m.id=c.marca_id
left join marketing_roteiros r on r.id=c.roteiro_id
left join lateral (select f.duracao_s, f.created_at, f.file_rel from marketing_creative_files f
                   where f.creative_id=c.id and f.file_mime ilike 'video/%' order by f.created_at desc limit 1) v on true
where c.aprovado and m.slug in ('uranyx','poofy') and (c.pushed_at at time zone 'America/Sao_Paulo')::date=d.dia
order by c.pushed_at;

\echo ### 4. o que saiu (ou falhou) no dia, por conta e horário
\echo ### marca | rede | conta | situação | origem | agendado | publicado | código | equipe | id do criativo | endereço da postagem | título
with d as (select coalesce(nullif(current_setting('validador.dia', true), '')::date, (now() at time zone 'America/Sao_Paulo')::date) dia)
select m.nome, p.plataforma, p.conta, p.status, p.origem,
       coalesce(to_char(p.agendado_para at time zone 'America/Sao_Paulo','HH24:MI'),'-'),
       coalesce(to_char(p.publicado_em at time zone 'America/Sao_Paulo','HH24:MI'),'-'),
       c.sku, coalesce(nullif(c.equipe,''),'casa'), c.id, coalesce(p.post_url,'-'),
       replace(left(coalesce(r.titulo, c.modelo, ''), 70), E'\n', ' ')
from marketing_postagens p
join d on true
join redes_sociais rs on rs.id=p.rede_social_id
join marcas m on m.id=rs.marca_id
join marketing_creatives c on c.id=p.creative_id
left join marketing_roteiros r on r.id=c.roteiro_id
where m.slug in ('uranyx','poofy')
  and (coalesce(p.publicado_em, p.agendado_para, p.created_at) at time zone 'America/Sao_Paulo')::date=d.dia
order by m.nome, coalesce(p.publicado_em, p.agendado_para, p.created_at), p.plataforma;

\echo ### 5. contas automáticas: grade, o que já saiu no dia e a fila (aprovado com vídeo que nunca foi tentado na conta)
\echo ### marca | rede | conta | hora de início | máximo por dia | intervalo (min) | postagens do dia | na fila
with d as (select coalesce(nullif(current_setting('validador.dia', true), '')::date, (now() at time zone 'America/Sao_Paulo')::date) dia)
select m.nome, rs.plataforma, rs.conta, rs.postagem_hora_inicio, rs.postagem_max_dia, rs.postagem_intervalo_min,
       (select count(*) from marketing_postagens p where p.rede_social_id=rs.id and p.status not in ('cancelado','falhou')
          and (coalesce(p.publicado_em, p.agendado_para) at time zone 'America/Sao_Paulo')::date=d.dia),
       case when rs.plataforma='shopee' then
         (select count(distinct c.id) from marketing_creatives c join marketing_creative_files f on f.creative_id=c.id
           where c.marca_id=rs.marca_id and c.aprovado and f.file_rel is not null and f.file_mime ilike 'video/%'
             and c.id not in (select p.creative_id from marketing_postagens p where p.rede_social_id=rs.id and p.creative_id is not null))
       else
         (select count(*) from marketing_creatives c join marketing_creative_files f on f.creative_id=c.id
           where c.marca_id=rs.marca_id and c.aprovado and f.file_rel is not null and f.file_mime ilike 'video/%'
             and f.id not in (select p.file_id from marketing_postagens p where p.rede_social_id=rs.id and p.file_id is not null))
       end
from redes_sociais rs join marcas m on m.id=rs.marca_id join d on true
where m.slug in ('uranyx','poofy') and rs.ativo and rs.postagem_auto and rs.postagem_hora_inicio is not null
order by 1,2,3;

\echo ### 6. quem é o próximo da fila em cada conta que não é Shopee (o que o robô pegaria agora)
\echo ### marca | rede | conta | posição na fila | aprovado em | código | id do criativo | título
select m.nome, rs.plataforma, rs.conta, coalesce(prox.fila_posicao::text,'-'),
       to_char(prox.pushed_at at time zone 'America/Sao_Paulo','DD/MM HH24:MI'), prox.sku, prox.id,
       replace(left(coalesce(prox.titulo,''), 70), E'\n', ' ')
from redes_sociais rs
join marcas m on m.id=rs.marca_id
left join lateral (
  select c.id, c.sku, c.fila_posicao, c.pushed_at, coalesce(r.titulo, c.modelo) titulo
  from marketing_creatives c
  join marketing_creative_files f on f.creative_id=c.id
  left join marketing_roteiros r on r.id=c.roteiro_id
  where c.marca_id=rs.marca_id and c.aprovado and f.file_rel is not null and f.file_mime ilike 'video/%'
    and f.id not in (select p.file_id from marketing_postagens p where p.rede_social_id=rs.id and p.file_id is not null)
  order by c.fila_posicao asc nulls last, c.created_at desc limit 1) prox on true
where m.slug in ('uranyx','poofy') and rs.ativo and rs.postagem_auto and rs.postagem_hora_inicio is not null and rs.plataforma<>'shopee'
order by 1,2,3;

\echo ### 7. visualizações na última leitura e na mesma idade (24 h e 72 h), postagens dos últimos 7 dias
\echo ### marca | rede | conta | publicado | idade (h) | views agora | views até 24 h | views até 72 h | curtidas | comentários | compart. | lido em | código | id do criativo | título
with pub as (
  select p.id, m.nome marca, p.plataforma, p.conta, p.publicado_em, p.creative_id
  from marketing_postagens p join redes_sociais rs on rs.id=p.rede_social_id join marcas m on m.id=rs.marca_id
  where p.status='publicado' and p.publicado_em >= now() - interval '7 days' and m.slug in ('uranyx','poofy'))
select pub.marca, pub.plataforma, pub.conta, to_char(pub.publicado_em at time zone 'America/Sao_Paulo','DD/MM HH24:MI'),
       round((extract(epoch from now()-pub.publicado_em)/3600)::numeric),
       coalesce(u.views::text,'sem leitura'),
       coalesce((select max(x.views)::text from marketing_postagem_metricas x where x.postagem_id=pub.id and x.erro is null
                  and coalesce(x.lido_em, x.dia) <= pub.publicado_em + interval '24 hours'),'-'),
       coalesce((select max(x.views)::text from marketing_postagem_metricas x where x.postagem_id=pub.id and x.erro is null
                  and coalesce(x.lido_em, x.dia) <= pub.publicado_em + interval '72 hours'),'-'),
       coalesce(u.curtidas::text,'-'), coalesce(u.comentarios::text,'-'), coalesce(u.compartilhamentos::text,'-'),
       coalesce(to_char(coalesce(u.lido_em, u.dia) at time zone 'America/Sao_Paulo','DD/MM HH24:MI'),'-'),
       c.sku, c.id, replace(left(coalesce(r.titulo, c.modelo, ''), 60), E'\n', ' ')
from pub
join marketing_creatives c on c.id=pub.creative_id
left join marketing_roteiros r on r.id=c.roteiro_id
left join lateral (select x.* from marketing_postagem_metricas x where x.postagem_id=pub.id and x.erro is null
                   order by coalesce(x.lido_em, x.dia) desc limit 1) u on true
order by pub.marca, pub.plataforma, pub.publicado_em desc;

\echo ### 8. o normal de cada conta: mediana das views até 24 h e até 72 h, postagens publicadas entre 3 e 45 dias atrás
\echo ### marca | rede | conta | postagens | mediana até 24 h | mediana até 72 h
with pub as (
  select p.id, m.nome marca, p.plataforma, p.conta, p.publicado_em
  from marketing_postagens p join redes_sociais rs on rs.id=p.rede_social_id join marcas m on m.id=rs.marca_id
  where p.status='publicado' and p.publicado_em between now() - interval '45 days' and now() - interval '3 days' and m.slug in ('uranyx','poofy')),
v as (select pub.*,
        (select max(x.views) from marketing_postagem_metricas x where x.postagem_id=pub.id and x.erro is null and coalesce(x.lido_em, x.dia) <= pub.publicado_em + interval '24 hours') v24,
        (select max(x.views) from marketing_postagem_metricas x where x.postagem_id=pub.id and x.erro is null and coalesce(x.lido_em, x.dia) <= pub.publicado_em + interval '72 hours') v72
      from pub)
select marca, plataforma, conta, count(*),
       coalesce(round((percentile_cont(0.5) within group (order by v24))::numeric)::text,'-'),
       coalesce(round((percentile_cont(0.5) within group (order by v72))::numeric)::text,'-')
from v group by 1,2,3 order by 1,2,3;

\echo ### 9. mesmice: os últimos 6 vídeos publicados de cada marca (um por criativo): código, personagens, duração, quem fez
\echo ### marca | saiu em | código | personagens | segundos | equipe | título
with porc as (
  select m.nome marca, p.creative_id, min(p.publicado_em) saiu
  from marketing_postagens p join redes_sociais rs on rs.id=p.rede_social_id join marcas m on m.id=rs.marca_id
  where p.status='publicado' and m.slug in ('uranyx','poofy') group by 1,2),
ord as (select *, row_number() over (partition by marca order by saiu desc) pos from porc)
select o.marca, to_char(o.saiu at time zone 'America/Sao_Paulo','DD/MM HH24:MI'), c.sku,
       coalesce((select string_agg(pe.nome, ' + ' order by pe.nome) from marketing_roteiro_personagens rp
                 join marketing_personagens pe on pe.id=rp.personagem_id where rp.roteiro_id=c.roteiro_id),'(sem personagem cadastrado)'),
       coalesce((select round(f.duracao_s)::text from marketing_creative_files f where f.creative_id=c.id and f.file_mime ilike 'video/%' order by f.created_at desc limit 1),'-'),
       coalesce(nullif(c.equipe,''),'casa'), replace(left(coalesce(r.titulo, c.modelo, ''), 70), E'\n', ' ')
from ord o join marketing_creatives c on c.id=o.creative_id left join marketing_roteiros r on r.id=c.roteiro_id
where o.pos<=6 order by o.marca, o.pos;
