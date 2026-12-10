# Ponte de São Paulo para a tela dos celulares (10/12/2026). Ver ../README.md.
# Só o aiohttp (versões e hashes fixos em requirements.txt, sem compilar nada) e
# o ponte_sp.py. Roda como 10022:10022, o mesmo dono do sshd do túnel: o
# authorized_keys que ela grava passa no StrictModes de lá.
FROM python:3.12-alpine

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
COPY requirements.txt /app/requirements.txt
RUN pip install --require-hashes --only-binary=:all: -r /app/requirements.txt

COPY ponte_sp.py /app/ponte_sp.py
RUN chmod 0644 /app/ponte_sp.py /app/requirements.txt

USER 10022:10022
EXPOSE 8080
CMD ["python", "/app/ponte_sp.py"]
