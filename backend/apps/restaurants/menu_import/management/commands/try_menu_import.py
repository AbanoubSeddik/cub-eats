"""Manual smoke test against the REAL Claude API (costs a few cents).

    cd backend
    ANTHROPIC_API_KEY=sk-ant-... python manage.py try_menu_import ~/menu1.jpg ~/menu2.jpg
    ANTHROPIC_API_KEY=sk-ant-... python manage.py try_menu_import ~/menu.pdf

Runs exactly the production path (upload validation/normalization ->
Claude -> sanitizing) and prints the draft items + token usage. Writes
nothing to the database.
"""

import json
from pathlib import Path

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management.base import BaseCommand, CommandError

from apps.restaurants.menu_import import claude_client
from apps.restaurants.menu_import.claude_client import ExtractionFailed
from apps.restaurants.menu_import.service import sanitize_extraction
from apps.restaurants.menu_import.uploads import UploadRejected, prepare_uploads


class Command(BaseCommand):
    help = "Extract a menu from photos/a PDF with the real Claude API and print the draft (no DB writes)."

    def add_arguments(self, parser):
        parser.add_argument("paths", nargs="+")

    def handle(self, *args, paths, **options):
        if not claude_client.is_configured():
            raise CommandError("ANTHROPIC_API_KEY is missing or a placeholder.")
        uploads = [SimpleUploadedFile(Path(p).name, Path(p).expanduser().read_bytes()) for p in paths]
        try:
            source = prepare_uploads(uploads)
        except UploadRejected as exc:
            raise CommandError(f"Upload rejected: {exc.code}")
        self.stdout.write(f"Sending {len(source.parts)} part(s), {source.page_count} page(s) to Claude…")
        try:
            outcome = claude_client.extract_menu(source, log_context="manual")
        except ExtractionFailed as exc:
            raise CommandError(f"Extraction failed: {exc.code} (usage: {exc.usage})")
        result = sanitize_extraction(outcome.extraction)
        self.stdout.write(json.dumps({"is_menu": outcome.extraction.is_menu, **result}, indent=2, ensure_ascii=False))
        usage = outcome.usage
        cost = usage["input_tokens"] * 4 / 1_000_000 + usage["output_tokens"] * 20 / 1_000_000
        self.stdout.write(self.style.SUCCESS(
            f"{len(result['items'])} items · model {usage['model']} · in {usage['input_tokens']} / out "
            f"{usage['output_tokens']} tokens · ≈ ${cost:.3f} at Opus 5.5 list price",
        ))
