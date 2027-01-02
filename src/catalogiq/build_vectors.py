"""Create a new offline FAISS folder for one prepared catalogue."""
import argparse
from pathlib import Path
from time import perf_counter

from .retrieval.semantic import MiniLM, MODELS, SemanticIndex, model_files
from .search import demo_engine


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    source = cli.add_mutually_exclusive_group(required=True)
    source.add_argument("--index", type=Path, help="Prepared catalogue directory")
    source.add_argument("--stationery", action="store_true")
    source.add_argument("--demo", action="store_true", help="Synthetic electronics")
    cli.add_argument("--encoder", choices=tuple(MODELS), default="english")
    cli.add_argument("--out", required=True, type=Path)
    cli.add_argument("--models", type=Path, default=Path("models"))
    cli.add_argument("--download", action="store_true", help="Fetch missing pinned model files")
    args = cli.parse_args()
    if args.out.exists():
        cli.error("Choose a new output folder")
    try:
        from .retrieval.persisted import save_index
        if args.download:
            model_files(args.models, MODELS[args.encoder], download=True)
        start = perf_counter()
        encoder = MiniLM(args.models, args.encoder)
        if args.index:
            reference = SemanticIndex(args.index, encoder)
        else:
            store = "stationery" if args.stationery else "electronics"
            reference = demo_engine(store=store, encoder=encoder).index
        meta = save_index(reference, args.out)
        print(f"Saved {meta['count']} products for {meta['catalog_id']} in {args.out} "
              f"({perf_counter() - start:.3f} s including model load)")
    except ImportError:
        cli.exit(1, "Install dependencies with python -m pip install -e '.[semantic]'\n")
    except (OSError, ValueError, RuntimeError) as exc:
        cli.exit(1, f"FAISS build failed: {exc}\n")


if __name__ == "__main__":
    main()
