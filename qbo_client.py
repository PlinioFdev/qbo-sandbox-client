#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
QuickBooks Online (v3) client — sandbox version
Implements OAuth 2.0 auth + refresh, endpoint functions (raw JSON),
and report parsing into monthly tables (pandas DataFrame).

Observação:
- Este cliente foi feito para a SANDBOX do QBO (QuickBooks Online).
- Ele usa OAuth 2.0 (Authorization Code) e faz refresh automático do token.
- Traz funções de leitura por entidade (retornando JSON bruto).
- Converte relatórios do endpoint /reports em tabelas mensais (pandas DataFrame).
"""

# Imports padrão / terceiros
import os, json, time, logging, argparse, pandas as pd, requests
from requests.auth import HTTPBasicAuth
from urllib.parse import urlencode

# Carrega automaticamente variáveis do arquivo .env (CLIENT_ID, SECRET, etc.)
from dotenv import load_dotenv
load_dotenv()

# Configuração básica de logging (útil para debug e acompanhamento)
logging.basicConfig(level=logging.INFO, format="[%(levelname)s] %(message)s")
LOG = logging.getLogger("qbo")

# Endpoints base e constantes do QBO
INTUIT_AUTH_BASE = "https://appcenter.intuit.com/connect/oauth2"  # URL onde o usuário autoriza o app
INTUIT_TOKEN_URL = "https://oauth.platform.intuit.com/oauth2/v1/tokens/bearer"  # URL para trocar code/refresh por tokens
QBO_BASE = "https://sandbox-quickbooks.api.intuit.com"  # Host da API de SANDBOX
TOKENS_PATH = ".qbo_tokens.json"  # Arquivo local onde salvamos os tokens
DEFAULT_MINOR_VERSION = "70"  # Minor version da API (mantém compatibilidade)
SCOPES = ["com.intuit.quickbooks.accounting"]  # Escopo de Accounting (dados contábeis)

def env(name, default=None):
    """Leitura segura de variável de ambiente (com default opcional)."""
    return os.environ.get(name, default)

# Variáveis de ambiente necessárias (definidas no .env)
CLIENT_ID = env("QBO_CLIENT_ID")
CLIENT_SECRET = env("QBO_CLIENT_SECRET")
REDIRECT_URI = env("QBO_REDIRECT_URI")
REALM_ID = env("QBO_REALM_ID")  # Também chamado de Company ID

# ----------------------
# OAuth / Auxiliares de Autenticação
# ----------------------
def save_tokens(tokens: dict):
    """Salva o dicionário de tokens (access_token, refresh_token, etc.) em arquivo local."""
    with open(TOKENS_PATH, "w") as f:
        json.dump(tokens, f, indent=2)

def load_tokens() -> dict | None:
    """Carrega tokens previamente salvos; retorna None se não existir."""
    if not os.path.exists(TOKENS_PATH):
        return None
    with open(TOKENS_PATH) as f:
        return json.load(f)

def refresh_token(tokens: dict) -> dict:
    """Realiza o refresh do access_token usando o refresh_token atual."""
    LOG.info("Refreshing access token...")
    data = {"grant_type": "refresh_token", "refresh_token": tokens["refresh_token"]}
    r = requests.post(
        INTUIT_TOKEN_URL,
        data=data,
        auth=HTTPBasicAuth(CLIENT_ID, CLIENT_SECRET),
        headers={"Accept": "application/json"},
    )
    if r.status_code != 200:
        # Se falhar, exponha a mensagem da API para facilitar o diagnóstico
        raise Exception(f"Refresh failed: {r.text}")
    new_tokens = r.json()
    # Algumas respostas não retornam um refresh_token novo; nesse caso, preservamos o antigo
    new_tokens["refresh_token"] = new_tokens.get("refresh_token", tokens["refresh_token"])
    new_tokens["created_at"] = time.time()  # marca quando foi obtido (para controle de expiração)
    save_tokens(new_tokens)
    return new_tokens

def get_access_token() -> str:
    """Obtém o access_token válido; faz refresh automático quando estiver perto de expirar."""
    tokens = load_tokens()
    if not tokens:
        raise Exception("No tokens found. Run with --auth-start and --auth-finish first.")
    # Renova ~1 minuto antes da expiração (expires_in é em segundos)
    if time.time() > tokens.get("created_at", 0) + tokens.get("expires_in", 3600) - 60:
        tokens = refresh_token(tokens)
    return tokens["access_token"]

def auth_start():
    """
    Inicia o fluxo de autorização:
    - Gera a URL para o usuário logar na Intuit e autorizar o app.
    - Após autorizar, a Intuit redireciona para REDIRECT_URI com ?code=...&realmId=...
    """
    if not all([CLIENT_ID, CLIENT_SECRET, REDIRECT_URI]):
        raise RuntimeError(
            "⚠️ Credenciais ausentes. Verifique seu arquivo .env (QBO_CLIENT_ID, QBO_CLIENT_SECRET, QBO_REDIRECT_URI)."
        )
    params = {
        "client_id": CLIENT_ID,
        "scope": " ".join(SCOPES),
        "redirect_uri": REDIRECT_URI,
        "response_type": "code",
        "state": "test123",  # pode ser usado para checagens anti-CSRF em produção
    }
    url = f"{INTUIT_AUTH_BASE}?{urlencode(params)}"
    print("🔗 Open this URL and authorize:\n", url)

def auth_finish(code: str):
    """
    Finaliza o fluxo de autorização:
    - Troca o authorization code por access_token e refresh_token.
    - Persiste os tokens em arquivo local.
    """
    data = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": REDIRECT_URI,
    }
    r = requests.post(
        INTUIT_TOKEN_URL,
        data=data,
        auth=HTTPBasicAuth(CLIENT_ID, CLIENT_SECRET),
        headers={"Accept": "application/json"},
    )
    if r.status_code != 200:
        raise Exception(f"Auth failed: {r.text}")
    tokens = r.json()
    tokens["created_at"] = time.time()
    save_tokens(tokens)
    print("✅ Tokens saved in .qbo_tokens.json")

# ----------------------
# Core HTTP / Query
# ----------------------
def qbo_get(path: str, params: dict | None = None) -> dict:
    """
    Helper genérico para GET na API do QBO.
    - Anexa o access_token no header.
    - Usa o REALM_ID (company) e a minorversion.
    - Tenta um refresh se receber 401 e repete a chamada uma vez.
    """
    token = get_access_token()
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "User-Agent": "Python QBO Client",
    }
    url = f"{QBO_BASE}/v3/company/{REALM_ID}/{path}?minorversion={DEFAULT_MINOR_VERSION}"
    r = requests.get(url, headers=headers, params=params)

    if r.status_code == 401:
        # Access token pode ter expirado — tenta refresh e refaz a requisição
        tokens = load_tokens()
        if tokens:
            refresh_token(tokens)
            token = get_access_token()
            headers["Authorization"] = f"Bearer {token}"
            r = requests.get(url, headers=headers, params=params)

    r.raise_for_status()  # levanta exceção se 4xx/5xx
    return r.json()

def qbo_query(sql: str) -> dict:
    """
    Executa uma consulta 'SQL-like' do QBO (SELECT ... FROM ...).
    Retorna o JSON bruto da API (empacotado em QueryResponse).
    """
    return qbo_get("query", {"query": sql})

# ----------------------
# Auxiliares para Query (paginações)
# ----------------------
def _unwrap_query(resp: dict, key: str):
    """Extrai a lista de itens (ex.: 'Account') de dentro de QueryResponse."""
    qr = resp.get("QueryResponse", {})
    return qr.get(key, []) or []

def qbo_query_paginated(entity: str, where: str | None = None, select: str = "*", maxresults: int = 1000):
    """
    Pagina resultados via STARTPOSITION/MAXRESULTS para uma entidade.
    - entity: nome da entidade do QBO (ex.: 'Invoice', 'Customer', etc.)
    - where: cláusula WHERE opcional (ex.: "TxnDate >= '2025-01-01'")
    - select: campos desejados (default '*')
    - maxresults: tamanho da página (limite da API é 1000)
    Retorna lista com todos os itens (JSONs).
    """
    start = 1
    records = []
    while True:
        where_clause = f" WHERE {where}" if where else ""
        sql = f"SELECT {select} FROM {entity}{where_clause} STARTPOSITION {start} MAXRESULTS {maxresults}"
        data = qbo_query(sql)
        items = _unwrap_query(data, entity)
        if not items:
            break
        records.extend(items)
        if len(items) < maxresults:
            break
        start += maxresults
    return records

# ----------------------
# Endpoints Contábeis (JSON bruto)
# ----------------------
def fun_get_accounts(where: str | None = None): return qbo_query_paginated("Account", where)
def fun_get_journalentries(where: str | None = None): return qbo_query_paginated("JournalEntry", where)
def fun_get_classes(where: str | None = None): return qbo_query_paginated("Class", where)
def fun_get_departments(where: str | None = None): return qbo_query_paginated("Department", where)
def fun_get_taxrates(where: str | None = None): return qbo_query_paginated("TaxRate", where)
def fun_get_taxcodes(where: str | None = None): return qbo_query_paginated("TaxCode", where)

# ----------------------
# Endpoints de Clientes e Vendas (JSON bruto)
# ----------------------
def fun_get_customers(where: str | None = None): return qbo_query_paginated("Customer", where)
def fun_get_invoices(where: str | None = None): return qbo_query_paginated("Invoice", where)
def fun_get_estimates(where: str | None = None): return qbo_query_paginated("Estimate", where)
def fun_get_salesreceipts(where: str | None = None): return qbo_query_paginated("SalesReceipt", where)
def fun_get_payments(where: str | None = None): return qbo_query_paginated("Payment", where)
def fun_get_creditmemos(where: str | None = None): return qbo_query_paginated("CreditMemo", where)

# ----------------------
# Endpoints de Funcionários (JSON bruto)
# ----------------------
def fun_get_employees(where: str | None = None): return qbo_query_paginated("Employee", where)
def fun_get_timeactivities(where: str | None = None): return qbo_query_paginated("TimeActivity", where)

# ----------------------
# Relatórios (JSON -> DataFrame mensal)
# ----------------------
from dateutil import parser as dateparser

def _qbo_report(name: str, params: dict | None = None):
    """
    Chama o endpoint /reports/<name> com parâmetros flexíveis.
    Exemplos válidos:
      - start_date, end_date (YYYY-MM-DD)
      - date_macro (ex.: ThisFiscalYearToDate, LastFiscalYear)
      - accounting_method (Accrual/Cash)
      - summarize_column_by ("Month" para colunas mensais)
    Retorna o JSON bruto do relatório.
    """
    params = params or {}
    # Filtra somente chaves com valor não-nulo
    q = {k: v for k, v in params.items() if v is not None}
    # Garante colunas mensais por padrão (quando possível)
    q.setdefault("summarize_column_by", "Month")
    return qbo_get(f"reports/{name}", q)

def _flatten_report_rows(row, collector, col_titles):
    """
    Percorre recursivamente a estrutura do relatório e coleta linhas 'Data'/'Summary'.
    - collector: lista de dicts onde iremos empilhar os resultados já 'achatados'
    - col_titles: títulos finais das colunas (a 1ª é rótulo; as demais, meses)
    """
    if row.get("type") == "Section" and "Rows" in row:
        for r in row["Rows"].get("Row", []):
            _flatten_report_rows(r, collector, col_titles)
        return
    if row.get("type") in ("Data", "Summary"):
        cells = row.get("ColData", [])
        label = cells[0].get("value", "") if cells else ""
        values = {}
        # As demais colunas são valores (por mês). Convertemos para float quando possível.
        for i, c in enumerate(cells[1:], start=1):
            title = col_titles[i] if i < len(col_titles) else f"col_{i}"
            val = c.get("value")
            try:
                values[title] = float(val.replace(",", "")) if val not in (None, "", "-") else 0.0
            except Exception:
                values[title] = 0.0
        item = {"label": label}
        item.update(values)
        collector.append(item)

def _report_to_monthly_df(report_json: dict, label_name: str = "Label") -> pd.DataFrame:
    """
    Converte o JSON de um relatório QBO em DataFrame:
      - A primeira coluna é um 'rótulo' (conta/cliente/vendor/total).
      - As demais colunas representam meses (normalizadas para YYYY-MM quando possível).
    """
    cols = report_json.get("Columns", {}).get("Column", [])
    rows = report_json.get("Rows", {}).get("Row", [])

    # Títulos de coluna que vêm do QBO (1ª coluna geralmente é vazia/descrição)
    col_titles_raw = [c.get("ColTitle", "") for c in cols]
    if not col_titles_raw:
        return pd.DataFrame()

    # Normaliza títulos de data para YYYY-MM (se a data for legível)
    col_titles = [col_titles_raw[0]]
    for t in col_titles_raw[1:]:
        norm = t
        try:
            dt = dateparser.parse(t, default=pd.Timestamp("2000-01-01"))
            norm = f"{dt.year:04d}-{dt.month:02d}"
        except Exception:
            # Se não for data, mantém como veio
            pass
        col_titles.append(norm)

    # 'Achata' as linhas do relatório em registros simples
    flat = []
    for r in rows:
        _flatten_report_rows(r, flat, col_titles)

    if not flat:
        return pd.DataFrame()

    # Monta o DataFrame e renomeia a coluna de rótulo
    df = pd.DataFrame(flat).rename(columns={"label": label_name})
    # Mantém apenas colunas únicas (há relatórios que repetem títulos)
    month_cols = [c for c in df.columns if c != label_name]
    seen, unique = set(), []
    for c in month_cols:
        if c not in seen:
            seen.add(c)
            unique.append(c)
    return df[[label_name] + unique]

# ----------------------
# Funções de Relatório (retornam DataFrame) – flexíveis
# ----------------------
def fun_report_profit_and_loss(start_date=None, end_date=None, accounting_method="Accrual", **kwargs):
    """Relatório de DRE (P&L) agregado por mês."""
    params = {"start_date": start_date, "end_date": end_date, "accounting_method": accounting_method}
    params.update(kwargs)
    rep = _qbo_report("ProfitAndLoss", params)
    return _report_to_monthly_df(rep, label_name="Account")

def fun_report_balance_sheet(start_date=None, end_date=None, accounting_method="Accrual", **kwargs):
    """Relatório de Balanço Patrimonial agregado por mês."""
    params = {"start_date": start_date, "end_date": end_date, "accounting_method": accounting_method}
    params.update(kwargs)
    rep = _qbo_report("BalanceSheet", params)
    return _report_to_monthly_df(rep, label_name="Account")

def fun_report_trial_balance(start_date=None, end_date=None, accounting_method="Accrual", **kwargs):
    """Relatório de Balancete agregado por mês."""
    params = {"start_date": start_date, "end_date": end_date, "accounting_method": accounting_method}
    params.update(kwargs)
    rep = _qbo_report("TrialBalance", params)
    return _report_to_monthly_df(rep, label_name="Account")

def fun_report_general_ledger(start_date=None, end_date=None, accounting_method="Accrual", **kwargs):
    """Razão Geral agregado por mês (quando aplicável)."""
    params = {"start_date": start_date, "end_date": end_date, "accounting_method": accounting_method}
    params.update(kwargs)
    rep = _qbo_report("GeneralLedger", params)
    return _report_to_monthly_df(rep, label_name="Account")

def fun_report_customer_balance(start_date=None, end_date=None, **kwargs):
    """Saldo de Clientes agregado por mês."""
    params = {"start_date": start_date, "end_date": end_date}
    params.update(kwargs)
    rep = _qbo_report("CustomerBalance", params)
    return _report_to_monthly_df(rep, label_name="Customer")

def fun_report_vendor_balance(start_date=None, end_date=None, **kwargs):
    """Saldo de Fornecedores agregado por mês."""
    params = {"start_date": start_date, "end_date": end_date}
    params.update(kwargs)
    rep = _qbo_report("VendorBalance", params)
    return _report_to_monthly_df(rep, label_name="Vendor")

# ----------------------
# DEMO (exemplos rápidos de uso)
# ----------------------
def demo():
    """
    Demonstração simples:
    - Faz duas consultas via SQL do QBO (Accounts/Customers).
    - Tenta gerar o P&L mensal no período informado.
    - Caso P&L não esteja disponível, tenta Trial Balance como fallback.
    """
    LOG.info("Fetching sample accounts and customers...")
    accounts = qbo_query("SELECT * FROM Account MAXRESULTS 5")
    customers = qbo_query("SELECT * FROM Customer MAXRESULTS 5")
    print("Accounts sample:", json.dumps(accounts.get("QueryResponse", {}), indent=2)[:500])
    print("Customers sample:", json.dumps(customers.get("QueryResponse", {}), indent=2)[:500])

    # P&L com datas explícitas (exemplo de período; ajuste conforme necessidade)
    try:
        print("\n[INFO] Profit and Loss (monthly) preview:")
        pnl_df = fun_report_profit_and_loss(
            start_date="2025-01-01",
            end_date="2025-10-20",
            accounting_method="Accrual",
            summarize_column_by="Month",
        )
        if not pnl_df.empty:
            print(pnl_df.head().to_string(index=False))
            return
        else:
            print("No P&L rows for this period. Trying Trial Balance...")
    except Exception as e:
        LOG.warning("P&L unavailable: %s", e)

    # Fallback: tenta Balancete no mesmo período
    try:
        print("\n[INFO] Trial Balance (monthly) preview:")
        tb_df = fun_report_trial_balance(
            start_date="2025-01-01",
            end_date="2025-10-20",
            accounting_method="Accrual",
            summarize_column_by="Month",
        )
        print(tb_df.head().to_string(index=False) if not tb_df.empty else "No Trial Balance rows.")
    except Exception as e:
        LOG.warning("Trial Balance unavailable: %s", e)

# Entrada da aplicação via linha de comando
if __name__ == "__main__":
    # Flags suportadas:
    # --auth-start  -> imprime a URL de autorização
    # --auth-finish "<code>" -> troca o code por tokens e salva localmente
    # --demo        -> executa uma demonstração básica (Queries + P&L mensal)
    ap = argparse.ArgumentParser()
    ap.add_argument("--auth-start", action="store_true")
    ap.add_argument("--auth-finish")
    ap.add_argument("--demo", action="store_true")
    args = ap.parse_args()

    if args.auth_start:
        auth_start()
    elif args.auth_finish:
        auth_finish(args.auth_finish)
    elif args.demo:
        demo()
