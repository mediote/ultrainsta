"""Domínio compartilhado da plataforma."""

import logging

# O httpx registra cada requisição em INFO com a URL completa, e as chamadas de token da Meta
# levam o token ou o segredo do app na query string. Nenhum serviço deve imprimir isso.
for _name in ("httpx", "httpcore"):
    logging.getLogger(_name).setLevel(logging.WARNING)
