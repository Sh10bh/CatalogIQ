"""Build or open the two synthetic catalogues bundled with the demo image."""
import argparse
from pathlib import Path
import tempfile
from threading import Lock

from .engine import SearchEngine
from .ingest import ingest
from .prepare import prepare
from .retrieval.bm25 import KeywordIndex
from .retrieval.hybrid import HybridIndex
from .retrieval.semantic import MODELS, MiniLM, SemanticIndex, model_files

STORES = {"demo_electronics": ("storefront.json", 4), "demo_stationery": ("stationery.json", 8)}


def build(root, encoder):
    from .retrieval.persisted import save_index
    if root.exists():
        raise ValueError("Use an empty destination for demo assets")
    root.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root.parent) as tmp:
        stage = Path(tmp) / "assets"
        for catalog, (filename, count) in STORES.items():
            folder = stage / catalog
            ingest(Path("examples") / filename, folder / "snapshot", catalog, "storefront")
            prepare(folder / "snapshot", folder / "corpus")
            reference = SemanticIndex(folder / "corpus", encoder)
            if len(reference) != count:
                raise ValueError("Unexpected sample count")
            save_index(reference, folder / "vectors")
        stage.rename(root)


class SharedEncoder:
    """One CPU model per process with a bounded inference working set."""

    def __init__(self, model):
        self.spec = model.spec
        self.model = model
        self.lock = Lock()

    def encode(self, texts):
        with self.lock:
            return self.model.encode(texts)


def load(root, model):
    from .retrieval.persisted import FaissIndex
    encoder = SharedEncoder(model)
    result = {}
    for catalog, (_, count) in STORES.items():
        folder = root / catalog
        corpus, snapshot = folder / "corpus", folder / "snapshot"
        keyword = KeywordIndex(corpus)
        dense = FaissIndex(corpus, encoder, folder / "vectors")
        if keyword.catalog_id != catalog or len(keyword) != count:
            raise ValueError("Incorrect catalogue in demo image")
        indexes = (keyword, dense, HybridIndex(keyword, dense))
        result[catalog] = {i.mode: SearchEngine(i, snapshot) for i in indexes}
        # Fail readiness on a broken model, even when the index loaded successfully.
        dense.search(catalog, "lamp" if catalog == "demo_electronics" else "notebook", 1)
    return result


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out", required=True, type=Path)
    cli.add_argument("--models", default=Path("models"), type=Path)
    cli.add_argument("--download", action="store_true")
    args = cli.parse_args()
    model_files(args.models, MODELS["english"], download=args.download)
    model = MiniLM(args.models, "english")
    build(args.out, model)
    load(args.out, model)
    print("Verified synthetic demo indexes for 4 electronics and 8 stationery products.")


if __name__ == "__main__":
    main()
