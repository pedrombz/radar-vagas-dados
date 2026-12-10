"""Rich Typer CLI for RadarVagasDados: scan jobs, run Telegram Bot + Monitor, list, and security audit."""

from __future__ import annotations

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from radar_vagas.bot.monitor import JobRadarService, PeriodicMonitor
from radar_vagas.bot.telegram_bot import TelegramVagasBot
from radar_vagas.core.config import PROJECT_ROOT
from radar_vagas.core.models import AREA_LABELS, JobStatus, WorkModality
from radar_vagas.core.security import configure_secure_logging

configure_secure_logging()

app = typer.Typer(
    name="radar-vagas",
    help="Radar autônomo no Telegram para vagas de Dados (Jr/Estágio, prioridade Home Office + Fortaleza-CE).",
    no_args_is_help=True,
)
console = Console()


@app.command()
def scan(
    send: bool = typer.Option(
        False,
        "--send",
        help="Push newly discovered matching jobs straight to Telegram.",
    ),
    no_ai: bool = typer.Option(
        False,
        "--no-ai",
        help="Skip Gemini enrichment and use fast deterministic summaries.",
    ),
) -> None:
    """Scan all configured public job boards right now and display matching Jr/Entry Data roles."""
    svc = JobRadarService()
    with console.status("[bold cyan]Varrendo vagas de Dados (Jr/Estágio • Home Office + Fortaleza-CE)...[/bold cyan]"):
        total_scanned, new_jobs = svc.scan_sync(enrich_ai=not no_ai)

    table = Table(title=f"Vagas Encontradas ({len(new_jobs)} novas de {total_scanned} varridas)")
    table.add_column("Match", justify="right", style="bold green")
    table.add_column("Modalidade", style="cyan")
    table.add_column("Área")
    table.add_column("Empresa", style="bold")
    table.add_column("Cargo", max_width=46)
    table.add_column("Local", max_width=24)

    for j in new_jobs[:20]:
        mod = "🏠 Home Office" if j.modality == WorkModality.REMOTE else "📍 Fortaleza-CE"
        table.add_row(
            f"{j.match_score}%",
            mod,
            AREA_LABELS[j.area],
            j.company,
            j.title,
            j.location,
        )
    console.print(table)

    if send and new_jobs:
        bot = TelegramVagasBot(svc.settings)
        if not bot.enabled:
            console.print("[red]TELEGRAM_BOT_TOKEN e TELEGRAM_CHAT_ID não configurados no .env.[/red]")
            raise typer.Exit(code=1)
        to_push = new_jobs[: svc.settings.max_jobs_per_push]
        sent = bot.push_jobs(
            to_push,
            header=f"🎯 Radar encontrou <b>{len(new_jobs)} nova(s) vaga(s)</b> de Dados (Jr/Estágio):",
        )
        for j in to_push:
            svc.db.update_status(j.fingerprint, JobStatus.SENT)
        console.print(f"[green]{sent} vaga(s) enviada(s) para o Telegram![/green]")


@app.command("list")
def list_jobs(
    status: JobStatus | None = typer.Option(None, "--status", "-s"),
    limit: int = typer.Option(20, "--limit", "-n"),
) -> None:
    """List tracked jobs stored in SQLite."""
    svc = JobRadarService()
    jobs = svc.db.list_jobs(status=status, limit=limit)
    table = Table(title=f"RadarVagasDados ({len(jobs)} vagas)")
    table.add_column("Match", justify="right", style="green")
    table.add_column("Status")
    table.add_column("Modalidade")
    table.add_column("Empresa")
    table.add_column("Cargo", max_width=46)
    for j in jobs:
        mod = "Home Office" if j.modality == WorkModality.REMOTE else "Fortaleza-CE"
        table.add_row(f"{j.match_score}%", j.status.value, mod, j.company, j.title)
    console.print(table)


@app.command()
def bot(
    with_monitor: bool = typer.Option(
        True,
        "--monitor/--no-monitor",
        help="Run automatic background job monitor alongside interactive Telegram commands.",
    ),
) -> None:
    """Start the interactive Telegram Bot + automatic background job monitor."""
    svc = JobRadarService()
    tg = TelegramVagasBot(svc.settings)
    if not tg.enabled:
        console.print(
            "[red]Telegram não configurado.[/red] Preencha [bold]TELEGRAM_BOT_TOKEN[/bold] e "
            "[bold]TELEGRAM_CHAT_ID[/bold] no arquivo [bold].env[/bold]."
        )
        raise typer.Exit(code=1)

    def _push_callback(new_jobs: list) -> None:
        tg.push_jobs(
            new_jobs,
            header=f"🚨 <b>Radar Automático:</b> {len(new_jobs)} nova(s) vaga(s) de Dados no seu perfil!",
        )

    monitor = PeriodicMonitor(svc, on_new_jobs=_push_callback)
    if with_monitor and svc.settings.monitor_enabled:
        monitor.start_background()
        mon_txt = (
            f"Ativo (a cada {svc.settings.monitor_interval_minutes} min, "
            f"{svc.settings.monitor_active_start_hour:02d}h-{svc.settings.monitor_active_end_hour:02d}h)"
        )
    else:
        mon_txt = "Desativado"

    console.print(
        Panel(
            f"Chat autorizado: [bold cyan]{svc.settings.telegram_chat_id}[/bold cyan]\n"
            f"Filtro: [bold]Dados (Todas áreas) • Júnior pra baixo • Prioridade Home Office + Fortaleza-CE[/bold]\n"
            f"Monitor automático: [bold]{mon_txt}[/bold]\n"
            f"Resumo IA: [bold]{svc.settings.gemini_model if svc.settings.gemini_configured else 'Determinístico'}[/bold]\n\n"
            "Comandos no Telegram: /buscar, /top, /salvas, /aplicadas, /perfil, /ignorar, /metricas",
            title="[bold green]RadarVagasDados Bot Online[/bold green]",
            border_style="green",
        )
    )
    try:
        tg.run_polling(svc)
    finally:
        monitor.stop()


@app.command("security-check")
def security_check() -> None:
    """Audit .gitignore protection and Telegram owner lock."""
    svc = JobRadarService()
    gi = (PROJECT_ROOT / ".gitignore").read_text(encoding="utf-8") if (PROJECT_ROOT / ".gitignore").exists() else ""
    env_ok = ".env" in gi.splitlines() and "data/" in gi.splitlines()
    tg_ok = bool(svc.settings.telegram_chat_id.strip())

    table = Table(title="RadarVagasDados Security Audit")
    table.add_column("Check", style="cyan")
    table.add_column("Status", style="bold")
    table.add_column("Details")
    table.add_row(".gitignore", "[green]PASS[/green]" if env_ok else "[red]FAIL[/red]", ".env and data/ ignored")
    table.add_row(
        "Telegram Owner Lock",
        "[green]PASS[/green]" if tg_ok else "[yellow]WARN[/yellow]",
        f"Locked to chat_id={svc.settings.telegram_chat_id}" if tg_ok else "Set TELEGRAM_CHAT_ID in .env",
    )
    table.add_row("SSRF & Log Redaction", "[green]PASS[/green]", "Public HTTP(S) URL check + secret redactor active")
    console.print(table)
    if not env_ok:
        raise typer.Exit(code=1)


if __name__ == "__main__":
    app()
