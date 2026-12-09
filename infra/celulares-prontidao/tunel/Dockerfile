# Túnel dos celulares de prontidão (09/12/2026): sshd só para os túneis
# reversos dos celulares. Ver README.md desta pasta.
# alpine:3 já está baixada no servidor (13 MB); o apk precisa de rede no build.
FROM alpine:3

# - usuário "tunel" (uid 10022), o único que entra; senha "*" e não "!": conta
#   sem senha, mas não "travada" (o sshd sem PAM recusa conta travada);
# - sem as chaves de servidor de exemplo da imagem: a única é a do volume.
RUN apk add --no-cache openssh-server \
 && addgroup -S -g 10022 tunel \
 && adduser -S -D -H -u 10022 -G tunel -h /var/lib/celulares-tunel -s /sbin/nologin tunel \
 && sed -i 's/^tunel:!*:/tunel:*:/' /etc/shadow \
 && mkdir -p /etc/celulares-tunel/chaves /var/lib/celulares-tunel/hostkeys /var/lib/celulares-tunel/publico \
 && chown tunel:tunel /var/lib/celulares-tunel/hostkeys /var/lib/celulares-tunel/publico \
 && chmod 0700 /var/lib/celulares-tunel/hostkeys \
 && chmod 0755 /etc/celulares-tunel /etc/celulares-tunel/chaves /var/lib/celulares-tunel \
 && rm -f /etc/ssh/ssh_host_* /etc/motd

COPY sshd_config /etc/celulares-tunel/sshd_config
COPY entrypoint.sh vigia.sh /usr/local/bin/
RUN chmod 0644 /etc/celulares-tunel/sshd_config \
 && chmod 0755 /usr/local/bin/entrypoint.sh /usr/local/bin/vigia.sh

USER 10022:10022
EXPOSE 2222
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
