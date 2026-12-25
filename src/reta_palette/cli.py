from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from reta_palette.constants import (
    DEFAULT_HOST,
    DEFAULT_PALETTES_FILE,
    DEFAULT_PORT,
    ENV_CODEX_URL,
    ENV_EDITOR_URL,
    ENV_PALETTES_FILE,
    ENV_THEME_FILE,
    resolve_theme_file,
)
from reta_palette.generator import (
    format_palette_css,
    format_palette_gpl,
    generate_palette,
    palette_to_dict,
    parse_css_colors,
)
from reta_palette.server import serve_catalog
from reta_palette.store import PaletteStoragePaths, PaletteStore, StorageError


def _add_serve_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--host", default=DEFAULT_HOST, help="Bind address")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="Listen port")
    parser.add_argument(
        "--palettes",
        default=os.environ.get(ENV_PALETTES_FILE) or str(DEFAULT_PALETTES_FILE),
        help="Path to palettes.json store",
    )
    parser.add_argument(
        "--theme",
        default=os.environ.get(ENV_THEME_FILE, ""),
        help="Path to shared reta-ui-theme.css file",
    )
    parser.add_argument(
        "--editor-url",
        default=os.environ.get(ENV_EDITOR_URL, ""),
        help="Optional pixel editor URL for Open Editor / Draw links",
    )
    parser.add_argument(
        "--codex-url",
        default=os.environ.get(ENV_CODEX_URL, ""),
        help="Optional reta-codex URL for Open Codex link",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Start server without opening browser",
    )
    parser.add_argument(
        "--keep-alive",
        action="store_true",
        help="Disable auto-shutdown when browser tabs close",
    )
    parser.add_argument(
        "--exit-if-no-client",
        action="store_true",
        help="Shutdown automatically if no browser tab connects after startup grace",
    )


def _cmd_generate(args: argparse.Namespace) -> int:
    input_path = Path(args.input)
    try:
        entries = parse_css_colors(input_path.read_text(encoding="utf-8"))
        palettes = [generate_palette(entry) for entry in entries]
    except (OSError, ValueError) as err:
        print(f"Error: {err}", file=sys.stderr)
        return 1

    if args.css:
        Path(args.css).write_text(format_palette_css(palettes), encoding="utf-8")
    if args.gpl:
        Path(args.gpl).write_text(format_palette_gpl(palettes), encoding="utf-8")
    if args.json:
        payload = [palette_to_dict(p, e.material) for p, e in zip(palettes, entries)]
        Path(args.json).write_text(
            json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    if not (args.css or args.gpl or args.json):
        sys.stdout.write(format_palette_css(palettes))
    return 0


def _cmd_export(args: argparse.Namespace) -> int:
    store = PaletteStore(
        PaletteStoragePaths(palettes_file=Path(args.palettes), seed_if_missing=False)
    )
    try:
        if args.json:
            if args.out:
                store.export_json_file(Path(args.out))
            else:
                sys.stdout.write(
                    json.dumps(store.export_json_dict(), indent=2, ensure_ascii=False) + "\n"
                )
            return 0
        output = store.export_gpl() if args.gpl else store.export_css()
        if args.out:
            Path(args.out).write_text(output, encoding="utf-8")
        else:
            sys.stdout.write(output)
    except (OSError, StorageError) as err:
        print(f"Error: {err}", file=sys.stderr)
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for reta-palette catalog and generators."""
    parser = argparse.ArgumentParser(
        prog="reta-palette",
        description="Perceptual Oklab/Oklch pixel-art palette generator and catalog.",
    )
    sub = parser.add_subparsers(dest="command")

    serve_p = sub.add_parser("serve", help="Start interactive web catalog")
    _add_serve_args(serve_p)

    gen_p = sub.add_parser("generate", help="Generate ramps from input CSS file")
    gen_p.add_argument("input", help="Source CSS file with --name: #HEX; tokens")
    gen_p.add_argument("--css", help="Write generated CSS variables to file")
    gen_p.add_argument("--gpl", help="Write GIMP Palette (.gpl) to file")
    gen_p.add_argument("--json", help="Write generated JSON ramps to file")

    exp_p = sub.add_parser("export", help="Export palettes.json to CSS, .gpl, or JSON")
    exp_p.add_argument(
        "--palettes",
        default=os.environ.get(ENV_PALETTES_FILE) or str(DEFAULT_PALETTES_FILE),
        help="Path to palettes.json store",
    )
    exp_format = exp_p.add_mutually_exclusive_group()
    exp_format.add_argument("--gpl", action="store_true", help="Export as .gpl instead of CSS")
    exp_format.add_argument(
        "--json",
        action="store_true",
        help="Export JSON store with fg.base and bg.base tones",
    )
    exp_p.add_argument("-o", "--out", help="Output file path (defaults to stdout)")

    # Allow running `reta-palette` directly without subcommand to launch catalog
    _add_serve_args(parser)

    args = parser.parse_args(argv)
    if args.command == "generate":
        return _cmd_generate(args)
    if args.command == "export":
        return _cmd_export(args)

    store = PaletteStore(PaletteStoragePaths(palettes_file=Path(args.palettes)))
    return serve_catalog(
        store,
        host=args.host,
        port=args.port,
        no_browser=args.no_browser,
        editor_url=args.editor_url,
        codex_url=args.codex_url,
        keep_alive=args.keep_alive,
        exit_if_no_client=args.exit_if_no_client,
        theme_file=resolve_theme_file(args.theme),
    )


if __name__ == "__main__":
    raise SystemExit(main())
