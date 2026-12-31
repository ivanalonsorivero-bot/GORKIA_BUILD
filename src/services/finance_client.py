"""Cliente ligero (httpx puro, cero pandas/numpy) para obtener fundamentales en tiempo real desde Yahoo Finance."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import re
import threading
from typing import Any
import unicodedata

import httpx
import time


class FinanceError(RuntimeError):
    """Error controlado al consultar datos fundamentales en Yahoo Finance."""


BROWSER_HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Accept": "application/json,text/plain,*/*",
}

QUOTE_SUMMARY_MODULES = (
    "assetProfile,price,summaryDetail,defaultKeyStatistics,"
    "financialData,incomeStatementHistory,balanceSheetHistory,cashflowStatementHistory"
)

TIMESERIES_TYPES = (
    "annualTotalRevenue,annualOperatingRevenue,annualEBIT,"
    "annualPretaxIncome,annualTaxProvision,annualInvestedCapital,"
    "annualFreeCashFlow,annualCashDividendsPaid"
)

_DIRECT_TICKER_RE = re.compile(r"^[A-Z0-9]{1,6}(?:[.\-][A-Z]{1,3})?$")
_PAREN_TICKER_RE = re.compile(r"\(([A-Z0-9]{1,6}(?:[.\-][A-Z]{1,3})?)\)\s*$")


def _strip_accents(text: str) -> str:
    norm = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in norm if not unicodedata.combining(ch))


def _num(node: Any, *keys: str) -> float | None:
    """Extrae un float seguro de estructuras anidadas de Yahoo Finance ({'raw': 12.3} o escalar)."""
    cur = node
    for k in keys:
        if not isinstance(cur, dict):
            return None
        cur = cur.get(k)
    if isinstance(cur, dict):
        if "raw" in cur and cur["raw"] is not None:
            cur = cur["raw"]
        else:
            return None
    if isinstance(cur, (int, float)) and not isinstance(cur, bool):
        val = float(cur)
        if val != val:  # NaN
            return None
        return val
    return None


def _str(node: Any, *keys: str) -> str:
    cur = node
    for k in keys:
        if not isinstance(cur, dict):
            return ""
        cur = cur.get(k)
    if isinstance(cur, dict):
        cur = cur.get("fmt") or cur.get("longFmt") or cur.get("raw") or ""
    return str(cur).strip() if cur is not None else ""


def _fmt_money(val: float | None, currency: str = "") -> str:
    if val is None:
        return "N/D"
    sign = "-" if val < 0 else ""
    abs_v = abs(val)
    cur_suffix = f" {currency}".rstrip()
    if abs_v >= 1e12:
        return f"{sign}{abs_v / 1e12:.2f} B (billones){cur_suffix}"
    if abs_v >= 1e9:
        return f"{sign}{abs_v / 1e9:.2f} MM{cur_suffix}"
    if abs_v >= 1e6:
        return f"{sign}{abs_v / 1e6:.1f} M{cur_suffix}"
    return f"{sign}{abs_v:,.2f}{cur_suffix}"


def _fmt_pct(val: float | None, decimals: int = 2) -> str:
    if val is None:
        return "N/D"
    return f"{val:.{decimals}f}%"


def _fmt_mult(val: float | None, decimals: int = 2) -> str:
    if val is None:
        return "N/D"
    return f"{val:.{decimals}f}x"


def split_ticker_queries(raw_text: str) -> list[str]:
    """Divide una cadena como 'Enagás, Novo Nordisk; PEP' en consultas limpias sin duplicados."""
    items: list[str] = []
    seen: set[str] = set()
    for part in re.split(r"[,;\n]+", raw_text or ""):
        clean = part.strip()
        if not clean:
            continue
        key = clean.lower()
        if key not in seen:
            seen.add(key)
            items.append(clean)
    return items


@dataclass
class AnnualFinancialPoint:
    year: str
    revenue: float | None = None
    ebit: float | None = None
    free_cash_flow: float | None = None
    dividends_paid: float | None = None


@dataclass
class CompanyFundamentals:
    query: str
    symbol: str
    name: str
    exchange: str = ""
    currency: str = ""
    financial_currency: str = ""
    sector: str = ""
    industry: str = ""
    fetched_at: str = ""

    # Precio y rango 52 semanas
    current_price: float | None = None
    market_cap: float | None = None
    enterprise_value: float | None = None
    fifty_two_week_high: float | None = None
    fifty_two_week_low: float | None = None
    drawdown_52w_pct: float | None = None

    # Valoración
    trailing_pe: float | None = None
    forward_pe: float | None = None
    ev_to_ebitda: float | None = None
    price_to_book: float | None = None
    fcf_yield_pct: float | None = None

    # Dividendo y cobertura por caja real (clave Gorka)
    dividend_yield_pct: float | None = None
    dividend_rate: float | None = None
    payout_eps_pct: float | None = None
    payout_fcf_pct: float | None = None
    free_cash_flow_ttm: float | None = None
    free_cash_flow_latest_fy: float | None = None
    dividends_paid_latest_fy: float | None = None

    # Rentabilidad y calidad del negocio (Moat)
    roe_pct: float | None = None
    roa_pct: float | None = None
    roic_est_pct: float | None = None
    gross_margin_pct: float | None = None
    operating_margin_pct: float | None = None
    revenue_growth_yoy_pct: float | None = None

    # Balance y solvencia
    total_cash: float | None = None
    total_debt: float | None = None
    net_debt: float | None = None
    ebitda: float | None = None
    net_debt_to_ebitda: float | None = None
    current_ratio: float | None = None

    # Tendencia histórica 3-4 años y alertas automáticas objetivas
    annual_history: list[AnnualFinancialPoint] = field(default_factory=list)
    alerts_and_notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CompanyFundamentals:
        hist_raw = data.get("annual_history") or []
        hist = [
            AnnualFinancialPoint(**h) if isinstance(h, dict) else h
            for h in hist_raw
        ]
        copy_data = dict(data)
        copy_data["annual_history"] = hist
        valid_keys = set(cls.__dataclass_fields__.keys())
        filtered = {k: v for k, v in copy_data.items() if k in valid_keys}
        return cls(**filtered)

    def to_card_summary(self) -> str:
        """Ficha compacta lista para rellenar automáticamente una tarjeta de Opción."""
        fin_cur = self.financial_currency or self.currency
        price_str = f"{self.current_price:.2f} {self.currency}".strip() if self.current_price is not None else "N/D"
        dd_str = f" ({self.drawdown_52w_pct:+.1f}% desde máx. 52s)" if self.drawdown_52w_pct is not None else ""
        nd_str = _fmt_mult(self.net_debt_to_ebitda)
        if self.net_debt is not None and self.net_debt < 0:
            nd_str = f"Caja neta positiva ({_fmt_money(abs(self.net_debt), fin_cur)})"

        lines = [
            f"[Datos Yahoo Finance en tiempo real · {self.symbol} · {self.fetched_at[:10]}]",
            f"• Negocio: {self.name} | Sector: {self.sector or 'N/D'} ({self.industry or 'N/D'})",
            f"• Cotización: {price_str}{dd_str} | Cap.: {_fmt_money(self.market_cap, self.currency)}",
            (
                f"• Valoración: PER {_fmt_mult(self.trailing_pe, 1)} | PER Est. {_fmt_mult(self.forward_pe, 1)} | "
                f"EV/EBITDA {_fmt_mult(self.ev_to_ebitda, 1)} | FCF Yield {_fmt_pct(self.fcf_yield_pct)}"
            ),
            (
                f"• Dividendo y Caja: Yield {_fmt_pct(self.dividend_yield_pct)} | "
                f"Payout FCF {_fmt_pct(self.payout_fcf_pct, 1)} | Payout BPA {_fmt_pct(self.payout_eps_pct, 1)}"
            ),
            (
                f"• Calidad y Rentabilidad: ROIC est. {_fmt_pct(self.roic_est_pct, 1)} | "
                f"ROE {_fmt_pct(self.roe_pct, 1)} | Margen Operativo {_fmt_pct(self.operating_margin_pct, 1)}"
            ),
            (
                f"• Balance: Deuda Neta/EBITDA {nd_str} | "
                f"Deuda Neta {_fmt_money(self.net_debt, fin_cur)} | FCF {_fmt_money(self.free_cash_flow_ttm or self.free_cash_flow_latest_fy, fin_cur)}"
            ),
        ]
        if self.alerts_and_notes:
            lines.append("• Avisos objetivos: " + " ; ".join(self.alerts_and_notes))
        return "\n".join(lines)

    def to_prompt_markdown(self) -> str:
        """Informe estructurado completo para inyectar al Cerebro de Gorka y mostrar en Trazabilidad."""
        fin_cur = self.financial_currency or self.currency
        price_str = f"{self.current_price:.2f} {self.currency}".strip() if self.current_price is not None else "N/D"
        range_52 = (
            f"{self.fifty_two_week_low:.2f} – {self.fifty_two_week_high:.2f} {self.currency} "
            f"(caída desde máx. 52s: {_fmt_pct(self.drawdown_52w_pct, 1)})"
            if self.fifty_two_week_low is not None and self.fifty_two_week_high is not None
            else "N/D"
        )
        nd_ebitda_str = _fmt_mult(self.net_debt_to_ebitda)
        if self.net_debt is not None and self.net_debt < 0:
            nd_ebitda_str += " (Caja neta > Deuda total)"

        lines = [
            f"### {self.name} (`{self.symbol}` · {self.exchange or 'Mercado'})",
            f"- **Sector / Industria:** {self.sector or 'N/D'} — {self.industry or 'N/D'}",
            f"- **Fecha de captura en tiempo real:** {self.fetched_at} (Moneda acción: `{self.currency or 'N/D'}` | Estados financieros: `{fin_cur or 'N/D'}`)",
            f"- **Precio actual:** {price_str} | **Rango 52 semanas:** {range_52} | **Capitalización:** {_fmt_money(self.market_cap, self.currency)}",
            (
                f"- **Valoración:** PER trailing `{_fmt_mult(self.trailing_pe, 1)}` | "
                f"PER forward `{_fmt_mult(self.forward_pe, 1)}` | "
                f"EV/EBITDA `{_fmt_mult(self.ev_to_ebitda, 1)}` | "
                f"P/Valor Contable `{_fmt_mult(self.price_to_book, 2)}` | "
                f"FCF Yield `{_fmt_pct(self.fcf_yield_pct)}`"
            ),
            (
                f"- **Dividendo y Cobertura de Caja:** Rentabilidad por dividendo `{_fmt_pct(self.dividend_yield_pct)}` "
                f"({f'{self.dividend_rate:.2f} {self.currency}/acción' if self.dividend_rate is not None else 'tasa N/D'}) | "
                f"**Payout sobre Free Cash Flow (últ. ejercicio):** `{_fmt_pct(self.payout_fcf_pct, 1)}` | "
                f"Payout contable sobre BPA: `{_fmt_pct(self.payout_eps_pct, 1)}`"
            ),
            (
                f"- **Calidad y Rentabilidad:** **ROIC estimado** `{_fmt_pct(self.roic_est_pct, 1)}` | "
                f"ROE `{_fmt_pct(self.roe_pct, 1)}` | ROA `{_fmt_pct(self.roa_pct, 1)}` | "
                f"Margen Bruto `{_fmt_pct(self.gross_margin_pct, 1)}` | "
                f"Margen Operativo `{_fmt_pct(self.operating_margin_pct, 1)}` | "
                f"Crecimiento ingresos YoY `{_fmt_pct(self.revenue_growth_yoy_pct, 1)}`"
            ),
            (
                f"- **Balance y Deuda:** **Deuda Neta / EBITDA:** `{nd_ebitda_str}` | "
                f"Caja y equiv.: `{_fmt_money(self.total_cash, fin_cur)}` | "
                f"Deuda Total: `{_fmt_money(self.total_debt, fin_cur)}` | "
                f"Deuda Neta: `{_fmt_money(self.net_debt, fin_cur)}` | "
                f"EBITDA: `{_fmt_money(self.ebitda, fin_cur)}` | "
                f"FCF TTM: `{_fmt_money(self.free_cash_flow_ttm, fin_cur)}`"
            ),
        ]

        if self.annual_history:
            lines.append("- **Evolución anual reciente (estados financieros oficiales):**")
            lines.append(
                f"  | Año | Ingresos ({fin_cur}) | EBIT ({fin_cur}) | Free Cash Flow ({fin_cur}) | Dividendos Pagados ({fin_cur}) | Payout FCF |"
            )
            lines.append("  |---|---|---|---|---|---|")
            for pt in self.annual_history:
                yr_payout = (
                    _fmt_pct((pt.dividends_paid / pt.free_cash_flow) * 100.0, 1)
                    if pt.dividends_paid is not None and pt.free_cash_flow and pt.free_cash_flow > 0
                    else ("FCF <= 0" if pt.dividends_paid and pt.free_cash_flow is not None and pt.free_cash_flow <= 0 else "N/D")
                )
                lines.append(
                    f"  | {pt.year} | {_fmt_money(pt.revenue)} | {_fmt_money(pt.ebit)} | "
                    f"{_fmt_money(pt.free_cash_flow)} | {_fmt_money(pt.dividends_paid)} | {yr_payout} |"
                )

        if self.alerts_and_notes:
            lines.append("- **Notas técnicas objetivas de los datos:**")
            for note in self.alerts_and_notes:
                lines.append(f"  * {note}")

        return "\n".join(lines)


def parse_quote_summary(
    symbol: str,
    result: dict[str, Any],
    *,
    query: str = "",
    timeseries: list[dict[str, Any]] | None = None,
) -> CompanyFundamentals:
    """Transforma el payload quoteSummary de Yahoo Finance en métricas fundamentales de inversión DGI."""
    profile = result.get("assetProfile") or {}
    price_mod = result.get("price") or {}
    summary = result.get("summaryDetail") or {}
    stats = result.get("defaultKeyStatistics") or {}
    fin = result.get("financialData") or {}

    inc_stmts = (result.get("incomeStatementHistory") or {}).get("incomeStatementHistory") or []
    bal_stmts = (result.get("balanceSheetHistory") or {}).get("balanceSheetStatements") or []
    cf_stmts = (result.get("cashflowStatementHistory") or {}).get("cashflowStatements") or []

    resolved_symbol = _str(price_mod, "symbol") or symbol.upper()
    name = (
        _str(price_mod, "longName")
        or _str(price_mod, "shortName")
        or resolved_symbol
    )
    exchange = _str(price_mod, "exchangeName") or _str(price_mod, "exchange")
    currency = _str(price_mod, "currency") or _str(summary, "currency")
    fin_currency = _str(fin, "financialCurrency") or currency
    sector = _str(profile, "sector")
    industry = _str(profile, "industry")

    current_price = _num(fin, "currentPrice")
    if current_price is None:
        current_price = _num(price_mod, "regularMarketPrice")

    market_cap = _num(price_mod, "marketCap")
    if market_cap is None:
        market_cap = _num(summary, "marketCap")
    enterprise_value = _num(stats, "enterpriseValue")

    high_52 = _num(summary, "fiftyTwoWeekHigh")
    low_52 = _num(summary, "fiftyTwoWeekLow")
    drawdown_52: float | None = None
    if current_price is not None and high_52 and high_52 > 0:
        drawdown_52 = ((current_price - high_52) / high_52) * 100.0

    trailing_pe = _num(summary, "trailingPE")
    forward_pe = _num(summary, "forwardPE")
    if forward_pe is None:
        forward_pe = _num(stats, "forwardPE")
    ev_to_ebitda = _num(stats, "enterpriseToEbitda")
    price_to_book = _num(stats, "priceToBook")

    # Dividendo
    raw_div_yield = _num(summary, "dividendYield")
    if raw_div_yield is None:
        raw_div_yield = _num(summary, "trailingAnnualDividendYield")
    div_yield_pct = (raw_div_yield * 100.0 if raw_div_yield <= 1.5 else raw_div_yield) if raw_div_yield is not None else None

    div_rate = _num(summary, "dividendRate")
    if div_rate is None:
        div_rate = _num(summary, "trailingAnnualDividendRate")

    raw_payout = _num(summary, "payoutRatio")
    payout_eps_pct = (raw_payout * 100.0) if raw_payout is not None else None

    # Rentabilidad y márgenes (financialData)
    roe_raw = _num(fin, "returnOnEquity")
    roa_raw = _num(fin, "returnOnAssets")
    gm_raw = _num(fin, "grossMargins")
    om_raw = _num(fin, "operatingMargins")
    rev_g_raw = _num(fin, "revenueGrowth")

    roe_pct = roe_raw * 100.0 if roe_raw is not None else None
    roa_pct = roa_raw * 100.0 if roa_raw is not None else None
    gross_margin_pct = gm_raw * 100.0 if gm_raw is not None else None
    operating_margin_pct = om_raw * 100.0 if om_raw is not None else None
    revenue_growth_pct = rev_g_raw * 100.0 if rev_g_raw is not None else None

    # Balance y FCF
    total_cash = _num(fin, "totalCash")
    total_debt = _num(fin, "totalDebt")
    ebitda = _num(fin, "ebitda")
    fcf_ttm = _num(fin, "freeCashflow")
    current_ratio = _num(fin, "currentRatio")

    # Fallback desde el último balance anual si financialData no trae caja/deuda
    if bal_stmts:
        b0 = bal_stmts[0]
        if total_cash is None:
            cash_only = _num(b0, "cash") or 0.0
            st_inv = _num(b0, "shortTermInvestments") or 0.0
            if _num(b0, "cash") is not None or _num(b0, "shortTermInvestments") is not None:
                total_cash = cash_only + st_inv
        if total_debt is None:
            lt_debt = _num(b0, "longTermDebt") or 0.0
            st_debt = _num(b0, "shortLongTermDebt") or 0.0
            if _num(b0, "longTermDebt") is not None or _num(b0, "shortLongTermDebt") is not None:
                total_debt = lt_debt + st_debt

    net_debt: float | None = None
    if total_debt is not None and total_cash is not None:
        net_debt = total_debt - total_cash
    elif total_debt is not None:
        net_debt = total_debt

    net_debt_to_ebitda: float | None = None
    if net_debt is not None and ebitda is not None and ebitda > 0:
        net_debt_to_ebitda = net_debt / ebitda

    # Historial anual (3-4 ejercicios): Ingresos, EBIT, FCF y Dividendos Pagados
    by_year: dict[str, AnnualFinancialPoint] = {}

    for inc in inc_stmts[:4]:
        yr = (_str(inc, "endDate") or "")[:4]
        if not yr:
            continue
        pt = by_year.setdefault(yr, AnnualFinancialPoint(year=yr))
        pt.revenue = _num(inc, "totalRevenue")
        pt.ebit = _num(inc, "ebit")
        if pt.ebit is None:
            pt.ebit = _num(inc, "operatingIncome")

    for cf in cf_stmts[:4]:
        yr = (_str(cf, "endDate") or "")[:4]
        if not yr:
            continue
        pt = by_year.setdefault(yr, AnnualFinancialPoint(year=yr))
        direct_fcf = _num(cf, "freeCashFlow")
        if direct_fcf is not None:
            pt.free_cash_flow = direct_fcf
        else:
            ocf = _num(cf, "totalCashFromOperatingActivities")
            capex = _num(cf, "capitalExpenditures")
            if ocf is not None and capex is not None:
                pt.free_cash_flow = ocf + capex if capex <= 0 else ocf - capex
            elif ocf is not None:
                pt.free_cash_flow = ocf

        divs_raw = _num(cf, "dividendsPaid")
        if divs_raw is not None:
            pt.dividends_paid = abs(divs_raw)

    # Enriquecer con fundamentals-timeseries oficial de Yahoo (cubre la deprecación de *StatementHistory)
    ts_ebit_by_yr: dict[str, float] = {}
    ts_pretax_by_yr: dict[str, float] = {}
    ts_tax_by_yr: dict[str, float] = {}
    ts_invcap_by_yr: dict[str, float] = {}

    if timeseries:
        for item in timeseries:
            if not isinstance(item, dict):
                continue
            t_list = (item.get("meta") or {}).get("type") or []
            t_name = str(t_list[0]) if t_list else ""
            series = item.get(t_name) or []
            for entry in series:
                if not isinstance(entry, dict):
                    continue
                yr = str(entry.get("asOfDate") or "")[:4]
                val = _num(entry, "reportedValue")
                if not yr or val is None:
                    continue
                pt = by_year.setdefault(yr, AnnualFinancialPoint(year=yr))
                if t_name in ("annualTotalRevenue", "annualOperatingRevenue"):
                    if pt.revenue is None or t_name == "annualTotalRevenue":
                        pt.revenue = val
                elif t_name == "annualEBIT":
                    pt.ebit = val
                    ts_ebit_by_yr[yr] = val
                elif t_name == "annualFreeCashFlow":
                    pt.free_cash_flow = val
                elif t_name == "annualCashDividendsPaid":
                    pt.dividends_paid = abs(val)
                elif t_name == "annualPretaxIncome":
                    ts_pretax_by_yr[yr] = val
                elif t_name == "annualTaxProvision":
                    ts_tax_by_yr[yr] = val
                elif t_name == "annualInvestedCapital":
                    ts_invcap_by_yr[yr] = val

    annual_history = sorted(by_year.values(), key=lambda x: x.year, reverse=True)[:4]

    fcf_latest_fy = annual_history[0].free_cash_flow if annual_history else None
    divs_latest_fy = annual_history[0].dividends_paid if annual_history else None

    payout_fcf_pct: float | None = None
    alerts: list[str] = []

    if divs_latest_fy is not None and fcf_latest_fy is not None:
        if fcf_latest_fy > 0:
            payout_fcf_pct = (divs_latest_fy / fcf_latest_fy) * 100.0
            if payout_fcf_pct > 95.0:
                alerts.append(
                    f"Payout sobre FCF elevado ({payout_fcf_pct:.1f}%): el dividendo consume casi todo o más que el flujo de caja libre del último ejercicio."
                )
        elif divs_latest_fy > 0:
            alerts.append(
                "ALERTA DE CAJA: Free Cash Flow anual nulo o negativo en el último ejercicio mientras paga dividendos."
            )

    # Estimación de ROIC = NOPAT / Capital Invertido (último ejercicio anual)
    roic_est_pct: float | None = None
    if ts_invcap_by_yr and ts_ebit_by_yr:
        latest_roic_yr = sorted(set(ts_invcap_by_yr) & set(ts_ebit_by_yr), reverse=True)
        if latest_roic_yr:
            ryr = latest_roic_yr[0]
            ebit_ts = ts_ebit_by_yr[ryr]
            inv_cap_ts = ts_invcap_by_yr[ryr]
            ebt_ts = ts_pretax_by_yr.get(ryr)
            tax_ts = ts_tax_by_yr.get(ryr)
            tax_rate_ts = 0.21
            if ebt_ts and ebt_ts > 0 and tax_ts is not None:
                tax_rate_ts = max(0.0, min(0.35, tax_ts / ebt_ts))
            if inv_cap_ts > 0:
                roic_est_pct = ((ebit_ts * (1.0 - tax_rate_ts)) / inv_cap_ts) * 100.0

    if roic_est_pct is None and inc_stmts and bal_stmts:
        inc0 = inc_stmts[0]
        bal0 = bal_stmts[0]
        ebit0 = _num(inc0, "ebit")
        if ebit0 is None:
            ebit0 = _num(inc0, "operatingIncome")
        ebt0 = _num(inc0, "incomeBeforeTax")
        tax0 = _num(inc0, "incomeTaxExpense")
        tax_rate = 0.21
        if ebt0 and ebt0 > 0 and tax0 is not None:
            tax_rate = max(0.0, min(0.35, tax0 / ebt0))

        equity0 = _num(bal0, "totalStockholderEquity")
        debt0 = total_debt
        cash0 = total_cash or 0.0
        if ebit0 is not None and equity0 is not None and debt0 is not None:
            invested_capital = equity0 + debt0 - cash0
            if invested_capital > 0:
                nopat = ebit0 * (1.0 - tax_rate)
                roic_est_pct = (nopat / invested_capital) * 100.0

    # FCF Yield (solo cuando la moneda de cotización coincide con la moneda de los estados financieros)
    fcf_yield_pct: float | None = None
    ref_fcf = fcf_ttm if fcf_ttm is not None else fcf_latest_fy
    if (
        ref_fcf is not None
        and market_cap
        and market_cap > 0
        and currency
        and fin_currency
        and currency.upper() == fin_currency.upper()
    ):
        fcf_yield_pct = (ref_fcf / market_cap) * 100.0
    elif currency and fin_currency and currency.upper() != fin_currency.upper():
        alerts.append(
            f"La acción cotiza en {currency} pero reporta estados financieros en {fin_currency} (ADR/cotización internacional); los ratios internos (Deuda Neta/EBITDA, Payout FCF, ROIC, ROE) son homogéneos en {fin_currency}."
        )

    # Avisos sectoriales importantes para el marco mental de Gorka
    sec_low = f"{sector} {industry}".lower()
    if "reit" in sec_low or "real estate" in sec_low:
        alerts.append(
            "Nota sectorial (REIT / Inmobiliario): en REITs la cobertura real del dividendo debe juzgarse sobre FFO/AFFO y no sobre el BPA o FCF industrial estándar."
        )
    elif "financial" in sec_low or "bank" in sec_low or "insurance" in sec_low:
        alerts.append(
            "Nota sectorial (Financiero / Banca / Seguros): las métricas industriales de EBITDA, Deuda Neta/EBITDA y FCF no aplican de forma estándar; priorizar ROE, solvencia regulatoria y sostenibilidad del beneficio."
        )

    fetched_now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    return CompanyFundamentals(
        query=query or resolved_symbol,
        symbol=resolved_symbol,
        name=name,
        exchange=exchange,
        currency=currency,
        financial_currency=fin_currency,
        sector=sector,
        industry=industry,
        fetched_at=fetched_now,
        current_price=current_price,
        market_cap=market_cap,
        enterprise_value=enterprise_value,
        fifty_two_week_high=high_52,
        fifty_two_week_low=low_52,
        drawdown_52w_pct=drawdown_52,
        trailing_pe=trailing_pe,
        forward_pe=forward_pe,
        ev_to_ebitda=ev_to_ebitda,
        price_to_book=price_to_book,
        fcf_yield_pct=fcf_yield_pct,
        dividend_yield_pct=div_yield_pct,
        dividend_rate=div_rate,
        payout_eps_pct=payout_eps_pct,
        payout_fcf_pct=payout_fcf_pct,
        free_cash_flow_ttm=fcf_ttm,
        free_cash_flow_latest_fy=fcf_latest_fy,
        dividends_paid_latest_fy=divs_latest_fy,
        roe_pct=roe_pct,
        roa_pct=roa_pct,
        roic_est_pct=roic_est_pct,
        gross_margin_pct=gross_margin_pct,
        operating_margin_pct=operating_margin_pct,
        revenue_growth_yoy_pct=revenue_growth_pct,
        total_cash=total_cash,
        total_debt=total_debt,
        net_debt=net_debt,
        ebitda=ebitda,
        net_debt_to_ebitda=net_debt_to_ebitda,
        current_ratio=current_ratio,
        annual_history=annual_history,
        alerts_and_notes=alerts,
    )


class YahooFinanceClient:
    """Cliente Yahoo Finance ligero con gestión automática de sesión (cookie + crumb en memoria)."""

    SEARCH_URL = "https://query2.finance.yahoo.com/v1/finance/search"
    COOKIE_URL = "https://fc.yahoo.com"
    CRUMB_URLS = (
        "https://query2.finance.yahoo.com/v1/test/getcrumb",
        "https://query1.finance.yahoo.com/v1/test/getcrumb",
    )
    QUOTE_SUMMARY_URLS = (
        "https://query2.finance.yahoo.com/v10/finance/quoteSummary/{symbol}",
        "https://query1.finance.yahoo.com/v10/finance/quoteSummary/{symbol}",
    )
    TIMESERIES_URL = (
        "https://query2.finance.yahoo.com/ws/fundamentals-timeseries/v1/finance/timeseries/{symbol}"
    )

    _session_lock = threading.Lock()
    _cached_cookies: httpx.Cookies | None = None
    _cached_crumb: str = ""

    def __init__(self, timeout_seconds: float = 18.0) -> None:
        self.timeout_seconds = timeout_seconds

    @classmethod
    def _clear_session_cache(cls) -> None:
        with cls._session_lock:
            cls._cached_cookies = None
            cls._cached_crumb = ""

    def _ensure_session(self, client: httpx.Client, *, force_refresh: bool = False) -> str:
        with self._session_lock:
            if not force_refresh and self._cached_crumb and self._cached_cookies is not None:
                client.cookies.update(self._cached_cookies)
                return self._cached_crumb

        # 1) Obtener cookie de sesión de Yahoo
        try:
            client.get(self.COOKIE_URL, follow_redirects=True)
        except httpx.HTTPError:
            pass

        # 2) Obtener crumb asociado a la cookie
        crumb = ""
        last_err = ""
        for url in self.CRUMB_URLS:
            try:
                r = client.get(url, follow_redirects=True)
                txt = r.text.strip()
                if r.status_code == 200 and txt and "{" not in txt and "<" not in txt and len(txt) <= 32:
                    crumb = txt
                    break
                last_err = f"HTTP {r.status_code}: {txt[:120]}"
            except httpx.HTTPError as exc:
                last_err = str(exc)

        if not crumb:
            raise FinanceError(
                f"No se pudo inicializar la sesión con Yahoo Finance ({last_err or 'crumb vacío'})."
            )

        with self._session_lock:
            YahooFinanceClient._cached_crumb = crumb
            jar = httpx.Cookies()
            jar.update(client.cookies)
            YahooFinanceClient._cached_cookies = jar
        return crumb

    def resolve_symbol(self, query: str, client: httpx.Client | None = None) -> str:
        """Resuelve un nombre de empresa ('Enagás', 'Novo Nordisk', 'PepsiCo - PEP') a su ticker oficial."""
        raw = (query or "").strip()
        if not raw:
            raise FinanceError("Introduce el nombre o ticker de una empresa.")

        # Caso 1: "PepsiCo (PEP)" o "Enagás (ENG.MC)"
        m_paren = _PAREN_TICKER_RE.search(raw)
        if m_paren:
            return m_paren.group(1).upper()

        # Caso 2: "PepsiCo - PEP" -> si el segmento derecho es un ticker claro
        if " - " in raw:
            left, right = [p.strip() for p in raw.split(" - ", 1)]
            if _DIRECT_TICKER_RE.match(right) and any(c.isupper() for c in right):
                return right.upper()
            raw = left or raw

        # Caso 3: Ticker directo escrito en mayúsculas o con sufijo de mercado (ej. ENG.MC, PEP, BRK-B)
        if _DIRECT_TICKER_RE.match(raw) and raw == raw.upper():
            return raw

        own_client = client is None
        http = client or httpx.Client(headers=BROWSER_HEADERS, timeout=self.timeout_seconds)
        try:
            candidates_to_try = [raw]
            ascii_q = _strip_accents(raw)
            if ascii_q.lower() != raw.lower():
                candidates_to_try.append(ascii_q)

            for q_attempt in candidates_to_try:
                r = http.get(
                    self.SEARCH_URL,
                    params={"q": q_attempt, "quotesCount": 8, "newsCount": 0},
                    follow_redirects=True,
                )
                if not r.is_success:
                    continue
                quotes = r.json().get("quotes") or []
                for preferred_type in ("EQUITY", "ETF"):
                    for q_item in quotes:
                        if q_item.get("quoteType") == preferred_type and q_item.get("symbol"):
                            return str(q_item["symbol"]).strip()
                if quotes and quotes[0].get("symbol"):
                    return str(quotes[0]["symbol"]).strip()
        except httpx.HTTPError as exc:
            raise FinanceError(f"Error de red buscando '{query}' en Yahoo Finance: {exc}") from exc
        finally:
            if own_client:
                http.close()

        raise FinanceError(
            f"No se encontró ninguna empresa cotizada para '{query}' en Yahoo Finance. "
            f"Prueba escribiendo su ticker oficial (ej.: ENG.MC, ITX.MC, PEP, NVO)."
        )

    def fetch_fundamentals(self, query_or_ticker: str) -> CompanyFundamentals:
        """Busca y descarga todos los fundamentales en tiempo real de una empresa o ticker."""
        clean_q = (query_or_ticker or "").strip()
        if not clean_q:
            raise FinanceError("Introduce el nombre o ticker de una empresa.")

        try:
            with httpx.Client(headers=BROWSER_HEADERS, timeout=self.timeout_seconds) as client:
                symbol = self.resolve_symbol(clean_q, client=client)
                result = self._fetch_quote_summary_raw(symbol, client=client)
                if result is None and symbol.upper() == clean_q.upper():
                    # Si parecía un ticker directo pero no existe (ej. "ENAGAS" en mayúsculas), buscar por nombre
                    symbol = self._force_search_symbol(clean_q, client=client)
                    result = self._fetch_quote_summary_raw(symbol, client=client)

                if not result:
                    raise FinanceError(
                        f"Yahoo Finance no devolvió estados financieros para '{clean_q}' ({symbol})."
                    )
                ts = self._fetch_timeseries_raw(symbol, client=client)
                return parse_quote_summary(symbol, result, query=clean_q, timeseries=ts)
        except FinanceError:
            raise
        except httpx.HTTPError as exc:
            raise FinanceError(f"Error de conexión con Yahoo Finance: {exc}") from exc

    def fetch_multiple(
        self, queries: list[str]
    ) -> tuple[list[CompanyFundamentals], list[str]]:
        """Obtiene fundamentales de varias empresas reutilizando la misma sesión HTTP."""
        results: list[CompanyFundamentals] = []
        warnings: list[str] = []
        seen_symbols: set[str] = set()

        clean_queries = [q.strip() for q in queries if q and q.strip()]
        if not clean_queries:
            return results, warnings

        try:
            with httpx.Client(headers=BROWSER_HEADERS, timeout=self.timeout_seconds) as client:
                for q in clean_queries:
                    try:
                        symbol = self.resolve_symbol(q, client=client)
                        raw = self._fetch_quote_summary_raw(symbol, client=client)
                        if raw is None and symbol.upper() == q.upper():
                            symbol = self._force_search_symbol(q, client=client)
                            raw = self._fetch_quote_summary_raw(symbol, client=client)
                        if not raw:
                            warnings.append(f"Sin datos en Yahoo Finance para '{q}'.")
                            continue
                        if symbol in seen_symbols:
                            continue
                        seen_symbols.add(symbol)
                        ts = self._fetch_timeseries_raw(symbol, client=client)
                        results.append(parse_quote_summary(symbol, raw, query=q, timeseries=ts))
                    except FinanceError as exc:
                        warnings.append(str(exc))
        except httpx.HTTPError as exc:
            warnings.append(f"Error de red con Yahoo Finance: {exc}")

        return results, warnings

    def _force_search_symbol(self, query: str, *, client: httpx.Client) -> str:
        for q_attempt in (query, _strip_accents(query)):
            r = client.get(
                self.SEARCH_URL,
                params={"q": q_attempt, "quotesCount": 8, "newsCount": 0},
                follow_redirects=True,
            )
            if not r.is_success:
                continue
            quotes = r.json().get("quotes") or []
            for q_item in quotes:
                if q_item.get("quoteType") in ("EQUITY", "ETF") and q_item.get("symbol"):
                    return str(q_item["symbol"]).strip()
        raise FinanceError(
            f"No se encontró el activo '{query}' en Yahoo Finance. Prueba con su ticker (ej. ENG.MC, PEP)."
        )

    def _fetch_quote_summary_raw(
        self, symbol: str, *, client: httpx.Client
    ) -> dict[str, Any] | None:
        for attempt in range(2):
            crumb = self._ensure_session(client, force_refresh=(attempt > 0))
            for url_tpl in self.QUOTE_SUMMARY_URLS:
                url = url_tpl.format(symbol=symbol)
                r = client.get(
                    url,
                    params={"modules": QUOTE_SUMMARY_MODULES, "crumb": crumb},
                    follow_redirects=True,
                )
                if r.status_code in (401, 403) and attempt == 0:
                    self._clear_session_cache()
                    break
                if r.status_code == 404:
                    return None
                if not r.is_success:
                    continue
                payload = r.json()
                res_list = (payload.get("quoteSummary") or {}).get("result") or []
                if res_list and isinstance(res_list[0], dict):
                    return res_list[0]
                return None
        return None


    def _fetch_timeseries_raw(
        self, symbol: str, *, client: httpx.Client
    ) -> list[dict[str, Any]]:
        now = int(time.time())
        period1 = now - 5 * 365 * 86400
        try:
            r = client.get(
                self.TIMESERIES_URL.format(symbol=symbol),
                params={"type": TIMESERIES_TYPES, "period1": period1, "period2": now},
                follow_redirects=True,
            )
            if not r.is_success:
                return []
            return (r.json().get("timeseries") or {}).get("result") or []
        except Exception:  # noqa: BLE001
            return []
