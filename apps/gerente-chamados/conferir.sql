-- Quem está com os chamados agora. Só lê; pode rodar a qualquer hora.
--   ssh davinci-prod "docker exec -i pg18 psql -U pguser -d davinci -At -F'|'" < apps/gerente-chamados/conferir.sql
set search_path=davinci;
select 'cerebro', nome, 'ligada=' || ligada, 'abre_ml=' || abre_ml, 'guarda=' || exclusivo,
       'ultima passada ' || coalesce(to_char(last_used_at at time zone 'America/Sao_Paulo', 'DD/MM HH24:MI'), 'nunca')
  from chamados_cerebros where revoked_at is null order by created_at;
select 'decisoes nas ultimas 24 h', autor_nome, count(*),
       'ultima ' || to_char(max(created_at) at time zone 'America/Sao_Paulo', 'DD/MM HH24:MI')
  from chamado_mensagem where tipo = 'analise' and created_at > now() - interval '24 hours'
 group by autor_nome order by 3 desc;
select 'chamados abertos', count(*) from chamados where resolvido is false;
