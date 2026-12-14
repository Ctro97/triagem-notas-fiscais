from contextlib import asynccontextmanager
from typing import Optional
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel
import base64
from pathlib import Path

from src.db import run_migrations
from src.service import (
    carregar_dados_iniciais,
    listar_notas,
    obter_detalhe_nota,
    processar_notas_pendentes,
    registrar_revisao_humana,
    resetar_base_demo,
)

LOGO_PATH = Path(__file__).resolve().parent / "logo_solides.png"
LOGO_B64 = base64.b64encode(LOGO_PATH.read_bytes()).decode("utf-8") if LOGO_PATH.exists() else ""


@asynccontextmanager
async def lifespan(app: FastAPI):
    run_migrations()
    yield


app = FastAPI(
    title="Triagem Inteligente de Notas Fiscais - Finance Engineer",
    description="Automação auditável e idempotente de conferência de NFs contra Pedidos de Compra.",
    version="1.0.0",
    lifespan=lifespan,
)


class RevisaoRequest(BaseModel):
    status: str  # "Aprovada" ou "Rejeitada"
    analista: str = "Analista Financeiro"
    justificativa: str


@app.get("/", include_in_schema=False)
def root():
    return RedirectResponse(url="/dashboard")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/carga")
def endpoint_carga():
    return carregar_dados_iniciais()


@app.post("/processar")
def endpoint_processar(usar_ia: bool = Query(default=True, description="Usa Gemini se GEMINI_API_KEY estiver configurada; false força fallback Regex.")):
    return processar_notas_pendentes(usar_ia=usar_ia)


@app.post("/resetar-demo")
def endpoint_resetar_demo():
    return resetar_base_demo()


@app.get("/notas")
def endpoint_listar_notas(status: Optional[str] = Query(default=None)):
    return {"total": len(res := listar_notas(status)), "notas": res}


@app.get("/notas/{nota_id}")
def endpoint_detalhe_nota(nota_id: str):
    detalhe = obter_detalhe_nota(nota_id)
    if not detalhe:
        raise HTTPException(status_code=404, detail=f"Nota '{nota_id}' não encontrada.")
    return detalhe


@app.post("/notas/{nota_id}/revisao")
def endpoint_revisao_humana(nota_id: str, payload: RevisaoRequest):
    try:
        return registrar_revisao_humana(
            nota_id=nota_id,
            novo_status=payload.status,
            analista=payload.analista,
            justificativa=payload.justificativa,
        )
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/dashboard", response_class=HTMLResponse, include_in_schema=False)
def dashboard():
    return """<!DOCTYPE html>
<html lang="pt-BR">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Triagem Fiscal | Finance Engineer</title>
  <script src="https://cdn.tailwindcss.com"></script>
</head>
<body class="bg-[#0B0D12] text-slate-100 min-h-screen font-sans antialiased">
  <!-- Linha institucional superior sutil -->
  <div class="h-1 w-full bg-gradient-to-r from-[#3D194F] via-[#3D194F] to-[#EB14ED]"></div>

  <div class="max-w-[1400px] mx-auto px-6 py-8">
    <!-- Header -->
    <div class="flex flex-col md:flex-row md:items-center md:justify-between gap-4 border-b border-slate-800/80 pb-6">
      <div>
        <div class="flex items-center gap-3">
          <img src="data:image/png;base64,{{LOGO_B64}}" alt="Sólides" class="h-5 w-auto opacity-95 -translate-y-[2px]" />
          <span class="text-slate-700">|</span>
          <span class="text-xs font-semibold uppercase tracking-wider text-[#F0EAF1]/70 leading-none">Finance Engineer</span>
        </div>
        <h1 class="text-2xl font-bold text-[#F0EAF1] mt-2.5">Triagem de Notas Fiscais — Contas a Pagar</h1>
        <p class="text-slate-400 text-sm mt-0.5">Conferência automatizada contra Pedidos de Compra com trilha de auditoria</p>
      </div>
      <div class="flex flex-wrap items-center gap-2.5">
        <label class="inline-flex items-center gap-2 px-3 py-2 rounded-lg bg-slate-900/80 border border-slate-800 text-xs font-medium text-slate-300 cursor-pointer select-none hover:border-slate-700 transition">
          <input type="checkbox" id="chkUsarIA" checked class="accent-[#EB14ED] w-3.5 h-3.5 cursor-pointer" />
          <span>Usar IA (Gemini)</span>
        </label>
        <button onclick="executarAcao('/carga', 'Carga inicial concluída!')" class="px-4 py-2 rounded-lg bg-slate-900 hover:bg-slate-800 text-slate-200 text-sm font-medium border border-slate-700/80 transition">
          1. Carregar Dados
        </button>
        <button onclick="processarNotas()" class="px-4 py-2 rounded-lg bg-[#3D194F] hover:bg-[#4e2165] text-[#F0EAF1] text-sm font-medium border border-[#EB14ED]/50 transition flex items-center gap-2">
          <span class="w-1.5 h-1.5 rounded-full bg-[#EB14ED]"></span>
          2. Processar Pendentes
        </button>
        <button onclick="resetarDemo()" class="px-3.5 py-2 rounded-lg bg-slate-950 hover:bg-rose-950/40 text-slate-400 hover:text-rose-300 text-sm font-medium border border-slate-800 transition">
          Resetar Demo
        </button>
        <a href="/docs" target="_blank" class="px-4 py-2 rounded-lg bg-slate-900 hover:bg-slate-800 text-[#F0EAF1]/90 text-sm font-medium border border-slate-800 transition">
          Swagger API
        </a>
      </div>
    </div>

    <div id="alerta" class="hidden mt-4 p-3 rounded-lg bg-emerald-950/60 border border-emerald-800/70 text-emerald-200 text-sm"></div>

    <!-- KPIs -->
    <div id="kpis" class="grid grid-cols-2 md:grid-cols-5 gap-4 my-6"></div>

    <!-- Filtros -->
    <div class="flex gap-2 mb-4 flex-wrap">
      <button onclick="carregarNotas('')" class="px-3.5 py-1.5 rounded-lg bg-slate-900 hover:bg-slate-800 text-slate-200 border border-slate-800 text-xs font-semibold transition">Todas</button>
      <button onclick="carregarNotas('Aprovada')" class="px-3.5 py-1.5 rounded-lg bg-slate-900 hover:bg-emerald-950/50 text-emerald-400 border border-slate-800 text-xs font-semibold transition">Aprovadas</button>
      <button onclick="carregarNotas('Revisão humana')" class="px-3.5 py-1.5 rounded-lg bg-slate-900 hover:bg-amber-950/50 text-amber-400 border border-slate-800 text-xs font-semibold transition">Revisão Humana</button>
      <button onclick="carregarNotas('Rejeitada')" class="px-3.5 py-1.5 rounded-lg bg-slate-900 hover:bg-rose-950/50 text-rose-400 border border-slate-800 text-xs font-semibold transition">Rejeitadas</button>
      <button onclick="carregarNotas('Duplicada')" class="px-3.5 py-1.5 rounded-lg bg-slate-900 hover:bg-[#3D194F]/40 text-[#F0EAF1] border border-slate-800 text-xs font-semibold transition">Duplicadas</button>
    </div>

    <!-- Tabela -->
    <div class="overflow-x-auto rounded-xl border border-slate-800/90 bg-slate-900/50">
      <table class="w-full text-left text-sm">
        <thead class="bg-[#3D194F]/35 text-[#F0EAF1]/80 uppercase text-xs font-semibold border-b border-slate-800">
          <tr>
            <th class="px-4 py-3.5 whitespace-nowrap">ID</th>
            <th class="px-4 py-3.5 whitespace-nowrap">CNPJ Emitente</th>
            <th class="px-4 py-3.5 whitespace-nowrap">NF</th>
            <th class="px-4 py-3.5 whitespace-nowrap">Pedido</th>
            <th class="px-4 py-3.5 whitespace-nowrap">Valor</th>
            <th class="px-4 py-3.5 whitespace-nowrap">Status</th>
            <th class="px-4 py-3.5 min-w-[300px]">Motivo</th>
            <th class="px-4 py-3.5 text-right whitespace-nowrap">Ações</th>
          </tr>
        </thead>
        <tbody id="tabela-notas" class="divide-y divide-slate-800/70"></tbody>
      </table>
    </div>

    <!-- Modal de Auditoria -->
    <div id="modal" class="hidden fixed inset-0 bg-black/80 backdrop-blur-xs flex items-center justify-center p-4 z-50">
      <div class="bg-slate-900 border border-slate-700 rounded-xl max-w-4xl w-full max-h-[88vh] flex flex-col p-6 shadow-2xl">
        <div class="flex justify-between items-center border-b border-slate-800 pb-3 mb-4 shrink-0">
          <h2 id="modal-titulo" class="text-lg font-bold text-[#F0EAF1]">Auditoria da Nota</h2>
          <button onclick="fecharModal()" class="text-slate-400 hover:text-white text-xl font-bold">&times;</button>
        </div>
        <pre id="modal-conteudo" class="text-xs bg-[#0B0D12] p-4 rounded-lg overflow-y-auto whitespace-pre-wrap break-words text-slate-300 border border-slate-800 leading-relaxed"></pre>
      </div>
    </div>
  </div>

  <script>
    const badgeClasses = {
      'Aprovada': 'bg-emerald-950/80 text-emerald-300 border-emerald-800/80',
      'Revisão humana': 'bg-amber-950/80 text-amber-300 border-amber-800/80',
      'Rejeitada': 'bg-rose-950/80 text-rose-300 border-rose-800/80',
      'Duplicada': 'bg-[#3D194F]/60 text-[#F0EAF1] border-[#EB14ED]/40',
    };

    function fmtBRL(v) {
      if (v === null || v === undefined) return '-';
      return Number(v).toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' });
    }

    async function executarAcao(url, msg) {
      const res = await fetch(url, { method: 'POST' });
      const data = await res.json();
      const box = document.getElementById('alerta');
      box.textContent = msg + ' ' + JSON.stringify(data);
      box.classList.remove('hidden');
      carregarNotas('');
    }

    async function processarNotas() {
      const usarIA = document.getElementById('chkUsarIA').checked;
      await executarAcao(`/processar?usar_ia=${usarIA}`, 'Processamento concluído!');
    }

    async function resetarDemo() {
      if (!confirm('Deseja limpar os dados atuais do banco para executar uma nova rodada de teste?')) return;
      await executarAcao('/resetar-demo', 'Base resetada!');
    }

    async function carregarNotas(statusFiltro) {
      const url = statusFiltro ? `/notas?status=${encodeURIComponent(statusFiltro)}` : '/notas';
      const res = await fetch(url);
      const data = await res.json();
      const notas = data.notas || [];

      if (!statusFiltro) renderKPIs(notas);

      const tbody = document.getElementById('tabela-notas');
      tbody.innerHTML = notas.map(n => {
        const st = n.status || 'Pendente';
        const badge = badgeClasses[st] || 'bg-slate-800 text-slate-300 border-slate-700';
        const btnRevisao = st === 'Revisão humana' ? `
          <button onclick="decidirRevisao('${n.id}', 'Aprovada')" class="px-2.5 py-1 rounded-md bg-emerald-700/90 hover:bg-emerald-600 text-xs font-medium text-white mr-1 transition">Aprovar</button>
          <button onclick="decidirRevisao('${n.id}', 'Rejeitada')" class="px-2.5 py-1 rounded-md bg-rose-700/90 hover:bg-rose-600 text-xs font-medium text-white mr-1 transition">Rejeitar</button>
        ` : '';
        return `
          <tr class="hover:bg-slate-800/40 transition">
            <td class="px-4 py-3.5 font-mono font-semibold text-[#F0EAF1] whitespace-nowrap">${n.id}</td>
            <td class="px-4 py-3.5 font-mono text-xs text-slate-300 whitespace-nowrap">${n.cnpj_emitente || '-'}</td>
            <td class="px-4 py-3.5 font-mono text-slate-300 whitespace-nowrap">${n.numero_nota || '-'}</td>
            <td class="px-4 py-3.5 font-mono text-slate-300 whitespace-nowrap">${n.numero_pedido || '-'}</td>
            <td class="px-4 py-3.5 font-semibold text-white whitespace-nowrap">${fmtBRL(n.valor_total)}</td>
            <td class="px-4 py-3.5 whitespace-nowrap"><span class="px-2.5 py-1 rounded-full text-xs font-medium border ${badge}">${st}</span></td>
            <td class="px-4 py-3.5 text-xs text-slate-300 leading-relaxed">${n.motivo || 'Aguardando processamento'}</td>
            <td class="px-4 py-3.5 text-right whitespace-nowrap">
              ${btnRevisao}
              <button onclick="verAuditoria('${n.id}')" class="px-2.5 py-1 rounded-md bg-slate-900 hover:bg-[#3D194F]/50 text-slate-200 text-xs font-medium border border-slate-700 transition">Auditoria</button>
            </td>
          </tr>
        `;
      }).join('');
    }

    function renderKPIs(notas) {
      const grupos = ['Aprovada', 'Revisão humana', 'Rejeitada', 'Duplicada'];
      const totalValor = notas.reduce((acc, n) => acc + (n.valor_total || 0), 0);
      let html = `
        <div class="p-4 rounded-xl bg-slate-900/70 border border-slate-800 border-l-4 border-l-[#EB14ED]">
          <div class="text-xs font-medium text-slate-400">Total de Notas</div>
          <div class="text-2xl font-bold text-[#F0EAF1] mt-1">${notas.length}</div>
          <div class="text-xs text-slate-400 mt-1">${fmtBRL(totalValor)}</div>
        </div>
      `;
      for (const g of grupos) {
        const sub = notas.filter(n => n.status === g);
        const soma = sub.reduce((acc, n) => acc + (n.valor_total || 0), 0);
        html += `
          <div class="p-4 rounded-xl bg-slate-900/70 border border-slate-800">
            <div class="text-xs font-medium text-slate-400">${g}</div>
            <div class="text-2xl font-bold text-white mt-1">${sub.length}</div>
            <div class="text-xs text-slate-400 mt-1">${fmtBRL(soma)}</div>
          </div>
        `;
      }
      document.getElementById('kpis').innerHTML = html;
    }

    async function verAuditoria(id) {
      const res = await fetch(`/notas/${id}`);
      const data = await res.json();
      document.getElementById('modal-titulo').textContent = `Trilha de Auditoria — Nota ${id}`;
      document.getElementById('modal-conteudo').textContent = JSON.stringify(data, null, 2);
      document.getElementById('modal').classList.remove('hidden');
    }

    function fecharModal() {
      document.getElementById('modal').classList.add('hidden');
    }

    async function decidirRevisao(id, status) {
      const justificativa = prompt(`Informe a justificativa para marcar ${id} como ${status}:`);
      if (!justificativa) return;
      await fetch(`/notas/${id}/revisao`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ status, analista: 'Analista Financeiro', justificativa })
      });
      carregarNotas('');
    }

    carregarNotas('');
  </script>
</body>
</html>""".replace("{{LOGO_B64}}", LOGO_B64)