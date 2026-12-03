from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from markitdown import MarkItDown


@dataclass
class ConversionResult:
    """Result of converting a single file to Markdown."""

    input_path: Path
    output_path: Path | None
    success: bool
    error: str | None = None
    char_count: int = 0


def _is_hidden_relative(path: Path, root: Path) -> bool:
    """Return True if any segment from root to path starts with a dot."""
    try:
        rel_parts = path.relative_to(root).parts
    except ValueError:
        return path.name.startswith(".")
    return any(part.startswith(".") for part in rel_parts)


def collect_input_files(paths: Sequence[str | Path]) -> list[Path]:
    """Expand files and directories into a deduplicated, ordered list of input files."""
    collected: list[Path] = []
    seen: set[Path] = set()

    def _add(file_path: Path) -> None:
        try:
            resolved = file_path.resolve()
        except OSError:
            resolved = file_path
        if resolved not in seen:
            seen.add(resolved)
            collected.append(resolved)

    for raw in paths:
        p = Path(raw)
        if not p.exists():
            continue
        if p.is_file():
            _add(p)
        elif p.is_dir():
            for child in sorted(p.rglob("*")):
                if not child.is_file():
                    continue
                if _is_hidden_relative(child, p):
                    continue
                if child.suffix.lower() == ".md":
                    continue
                _add(child)

    return collected


def resolve_output_path(
    input_path: Path,
    output_dir: Path | None = None,
    overwrite: bool = False,
) -> Path:
    """Compute the destination .md path, ensuring the target directory exists."""
    target_dir = output_dir if output_dir is not None else input_path.parent
    target_dir.mkdir(parents=True, exist_ok=True)

    candidate = target_dir / f"{input_path.stem}.md"
    if overwrite or not candidate.exists():
        return candidate

    index = 1
    while True:
        numbered = target_dir / f"{input_path.stem} ({index}).md"
        if not numbered.exists():
            return numbered
        index += 1


def convert_file(
    input_path: Path,
    output_dir: Path | None = None,
    overwrite: bool = False,
    md_instance: MarkItDown | None = None,
) -> ConversionResult:
    """Convert a single file to Markdown and write it to disk."""
    source = Path(input_path)
    try:
        if not source.is_file():
            return ConversionResult(
                input_path=source,
                output_path=None,
                success=False,
                error="找不到檔案或不是一般檔案",
            )

        engine = md_instance if md_instance is not None else MarkItDown()
        result = engine.convert(str(source))
        text = result.text_content or ""

        output_path = resolve_output_path(
            input_path=source,
            output_dir=output_dir,
            overwrite=overwrite,
        )
        output_path.write_text(text, encoding="utf-8")

        return ConversionResult(
            input_path=source,
            output_path=output_path,
            success=True,
            char_count=len(text),
        )
    except Exception as exc:
        return ConversionResult(
            input_path=source,
            output_path=None,
            success=False,
            error=str(exc) or exc.__class__.__name__,
        )
