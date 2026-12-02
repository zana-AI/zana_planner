"""Classify unlabeled PDFs in local asset storage. Reports counts in dry-run mode."""

import argparse
from collections import Counter

from repositories.content_repo import ContentRepository
from services.object_storage_service import ObjectStorageService
from services.pdf_metadata import read_pdf_metadata


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Save detected languages to the configured database")
    args = parser.parse_args()
    repo = ContentRepository()
    storage = ObjectStorageService()
    results = Counter()
    updated = 0
    for row in repo.list_unclassified_pdf_assets():
        uri = row["storage_uri"]
        if not uri.startswith("local://"):
            results["other storage"] += 1
            continue
        path = storage.resolve_local_storage_uri(uri)
        if not path.is_file():
            results["missing file"] += 1
            continue
        _, language = read_pdf_metadata(path)
        results[language or "undetermined"] += 1
        if args.apply and language and repo.fill_pdf_language(row["content_id"], row["asset_id"], language):
            updated += 1
    for label, count in sorted(results.items()):
        print(f"{label}: {count}")
    print(f"PDF language labels updated: {updated}")


if __name__ == "__main__":
    main()
