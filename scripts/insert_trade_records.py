#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Insert extracted stock trade records from a CSV file into portfolio_trades.

Reads DATABASE_URL from the repository root `.env.prod` file by default and
reuses the repository's DatabaseManager, PortfolioRepository, and
PortfolioService so symbol normalization, dedup_hash generation, account
validation, and portfolio snapshot cache invalidation stay consistent with the
main application.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import logging
import math
import sys
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from dotenv import dotenv_values  # noqa: E402
from sqlalchemy.engine import URL  # noqa: E402

from src.config import parse_postgresql_url  # noqa: E402
from src.repositories.portfolio_repo import (  # noqa: E402
    DuplicateTradeDedupHashError,
    DuplicateTradeUidError,
    PortfolioRepository,
)
from src.services.portfolio_service import (  # noqa: E402
    PortfolioConflictError,
    PortfolioOversellError,
    PortfolioService,
)
from src.storage import DatabaseManager  # noqa: E402

logger = logging.getLogger(__name__)

DEFAULT_ENV_FILE = REPO_ROOT / ".env.prod"
DEFAULT_NOTE = "extract_trade_csv"

HEADER_ALIASES: Dict[str, str] = {
    "trade_date": "trade_date",
    "date": "trade_date",
    "symbol": "symbol",
    "code": "symbol",
    "side": "side",
    "side(buy/sell)": "side",
    "quantity": "quantity",
    "qty": "quantity",
    "price": "price",
    "account_id": "account_id",
    "market": "market",
    "currency": "currency",
    "fee": "fee",
    "tax": "tax",
    "trade_uid": "trade_uid",
    "note": "note",
    "dedup_hash": "dedup_hash",
}

REQUIRED_FIELDS = ("trade_date", "symbol", "side", "quantity", "price")


@dataclass(frozen=True)
class ParsedTradeRow:
    """Normalized trade row parsed from CSV before DB insertion."""

    source_line_number: int
    account_id: int
    trade_date: date
    symbol: str
    side: str
    quantity: float
    price: float
    fee: float = 0.0
    tax: float = 0.0
    market: Optional[str] = None
    currency: Optional[str] = None
    trade_uid: Optional[str] = None
    note: Optional[str] = None
    dedup_hash: Optional[str] = None


def _resolve_sslrootcert(url: URL) -> URL:
    """Fall back to certifi's CA bundle when sslrootcert points to a missing file."""
    sslrootcert = url.query.get("sslrootcert")
    if isinstance(sslrootcert, (list, tuple)):
        sslrootcert = sslrootcert[-1] if sslrootcert else None
    if not isinstance(sslrootcert, str):
        return url

    cert_path = sslrootcert.strip()
    if not cert_path or cert_path.lower() == "system" or Path(cert_path).is_file():
        return url

    try:
        import certifi
    except ImportError:
        logger.warning(
            "Configured sslrootcert %s not found and certifi is unavailable",
            cert_path,
        )
        return url

    ca_bundle = Path(certifi.where())
    if not ca_bundle.is_file():
        return url

    normalized_ca = ca_bundle.as_posix()
    logger.info(
        "Configured sslrootcert %s not found; falling back to certifi CA bundle",
        cert_path,
    )
    updated_query = dict(url.query)
    updated_query["sslrootcert"] = normalized_ca
    return url.set(query=updated_query)


def load_database_url(env_file: Path) -> str:
    """Load and normalize DATABASE_URL from the specified env file."""
    if not env_file.is_file():
        raise FileNotFoundError(f"Env file not found: {env_file}")

    env_values = dotenv_values(env_file)
    raw_url = (env_values.get("DATABASE_URL") or "").strip()
    if not raw_url:
        raise ValueError(f"DATABASE_URL is not set in {env_file}")

    lower = raw_url.lower()
    if lower.startswith(("postgres://", "postgresql://", "postgresql+")):
        url = _resolve_sslrootcert(parse_postgresql_url(raw_url))
        return url.render_as_string(hide_password=False)
    return raw_url


def _normalize_header(header: str) -> str:
    compact = "".join((header or "").strip().lower().split())
    return HEADER_ALIASES.get(compact, compact)


def _parse_trade_date(raw: str) -> date:
    text = (raw or "").strip()
    if not text:
        raise ValueError("trade_date is required")
    # Support date-only strings as well as timestamp prefixes like "2026-11-29 10:30:00".
    date_part = text.split(" ", 1)[0].split("T", 1)[0]
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y%m%d", "%Y.%m.%d"):
        try:
            return datetime.strptime(date_part, fmt).date()
        except ValueError:
            continue
    return date.fromisoformat(date_part)


def _parse_side(raw: str) -> str:
    text = (raw or "").strip().lower()
    if text in {"buy", "b"} or "买入" in text or text.startswith("买"):
        return "buy"
    if text in {"sell", "s"} or "卖出" in text or text.startswith("卖"):
        return "sell"
    raise ValueError(f"Invalid side value: {raw!r} (expected buy or sell)")


def _parse_float(raw: Optional[str], *, field_name: str, default: Optional[float] = None) -> float:
    text = (raw or "").strip().replace(",", "")
    if not text:
        if default is not None:
            return default
        raise ValueError(f"{field_name} is required")
    value = float(text)
    if not math.isfinite(value):
        raise ValueError(f"{field_name} must be finite")
    return value


def _parse_account_id(raw: Optional[str], default_account_id: Optional[int]) -> int:
    text = (raw or "").strip()
    if text:
        try:
            account_id = int(text)
        except ValueError as exc:
            raise ValueError(f"Invalid account_id: {raw!r}") from exc
    elif default_account_id is not None:
        account_id = default_account_id
    else:
        raise ValueError("account_id is required (pass --account-id or include account_id column in CSV)")

    if account_id <= 0:
        raise ValueError(f"account_id must be > 0, got {account_id}")
    return account_id


def _read_csv_text(csv_path: Path) -> str:
    if not csv_path.is_file():
        raise FileNotFoundError(f"CSV file not found: {csv_path}")
    raw_bytes = csv_path.read_bytes()
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw_bytes.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError(f"Unable to decode CSV file {csv_path} as UTF-8 or GB18030")


def parse_trade_csv(
    csv_path: Path,
    *,
    default_account_id: Optional[int] = None,
    default_market: Optional[str] = None,
    default_currency: Optional[str] = None,
    default_note: Optional[str] = DEFAULT_NOTE,
) -> List[ParsedTradeRow]:
    """Parse and validate trade rows from a CSV file."""
    content = _read_csv_text(csv_path)
    lines = content.splitlines()
    reader = csv.DictReader(lines)
    if not reader.fieldnames:
        raise ValueError(f"CSV file has no header row: {csv_path}")

    normalized_headers = [_normalize_header(h) for h in reader.fieldnames]
    missing = [col for col in REQUIRED_FIELDS if col not in normalized_headers]
    if missing:
        raise ValueError(
            f"CSV missing required columns {missing}; found headers: {reader.fieldnames}"
        )

    rows: List[ParsedTradeRow] = []
    for line_no, raw_row in enumerate(reader, start=2):
        mapped: Dict[str, str] = {}
        for raw_key, raw_val in raw_row.items():
            if raw_key is None:
                continue
            key = _normalize_header(raw_key)
            val = (raw_val or "").strip() if isinstance(raw_val, str) else ""
            if key not in mapped or not mapped[key]:
                mapped[key] = val

        # Skip completely blank lines
        if not any(mapped.values()):
            continue

        try:
            account_id = _parse_account_id(mapped.get("account_id"), default_account_id)
            trade_date = _parse_trade_date(mapped.get("trade_date", ""))
            symbol = PortfolioService._normalize_symbol_for_storage(mapped.get("symbol", ""))
            if not symbol:
                raise ValueError("symbol is required")
            side = _parse_side(mapped.get("side", ""))
            quantity = _parse_float(mapped.get("quantity"), field_name="quantity")
            price = _parse_float(mapped.get("price"), field_name="price")
            if quantity <= 0 or price <= 0:
                raise ValueError("quantity and price must be > 0")
            fee = _parse_float(mapped.get("fee"), field_name="fee", default=0.0)
            tax = _parse_float(mapped.get("tax"), field_name="tax", default=0.0)
            if fee < 0 or tax < 0:
                raise ValueError("fee and tax must be >= 0")

            market = (mapped.get("market") or "").strip().lower() or (default_market or "").strip().lower() or None
            currency = (mapped.get("currency") or "").strip().upper() or (default_currency or "").strip().upper() or None
            trade_uid = (mapped.get("trade_uid") or "").strip() or None
            note = (mapped.get("note") or "").strip() or (default_note or "").strip() or None
            dedup_hash = (mapped.get("dedup_hash") or "").strip() or None
        except ValueError as exc:
            raise ValueError(f"CSV row {line_no}: {exc}") from exc

        rows.append(
            ParsedTradeRow(
                source_line_number=line_no,
                account_id=account_id,
                trade_date=trade_date,
                symbol=symbol,
                side=side,
                quantity=quantity,
                price=price,
                fee=fee,
                tax=tax,
                market=market,
                currency=currency,
                trade_uid=trade_uid,
                note=note,
                dedup_hash=dedup_hash,
            )
        )

    return rows


def build_dedup_hash(
    *,
    trade_date: date,
    symbol: str,
    side: str,
    quantity: float,
    price: float,
    fee: float,
    tax: float,
    currency: str,
    source_line_number: int,
) -> str:
    """Build deterministic dedup hash matching PortfolioImportService._build_dedup_hash."""
    payload = "|".join(
        [
            trade_date.isoformat(),
            symbol,
            side,
            f"{float(quantity):.8f}",
            f"{float(price):.8f}",
            f"{float(fee):.8f}",
            f"{float(tax):.8f}",
            currency,
            str(source_line_number),
        ]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def insert_trades(
    rows: Sequence[ParsedTradeRow],
    *,
    repo: PortfolioRepository,
    service: PortfolioService,
    dry_run: bool = False,
    skip_oversell_check: bool = False,
) -> Dict[str, Any]:
    """Insert parsed trade rows into portfolio_trades with deduplication."""
    # Sort chronologically (and buys before sells on the same day) so reverse-order
    # broker screenshots do not trigger false oversell errors.
    ordered_rows = sorted(
        rows,
        key=lambda r: (r.trade_date, 0 if r.side == "buy" else 1, r.source_line_number),
    )

    inserted_count = 0
    duplicate_count = 0
    failed_count = 0
    errors: List[str] = []
    inserted_ids: List[int] = []
    seen_trade_uids: set[Tuple[int, str]] = set()
    seen_dedup_hashes: set[Tuple[int, str]] = set()
    account_cache: Dict[int, Any] = {}

    for row in ordered_rows:
        try:
            account = account_cache.get(row.account_id)
            if account is None:
                account = repo.get_account(row.account_id, include_inactive=False)
                if account is None:
                    raise ValueError(f"Active account not found: account_id={row.account_id}")
                account_cache[row.account_id] = account

            market_norm = service._normalize_market(row.market or account.market)
            currency_norm = service._normalize_currency(
                row.currency or service._default_currency_for_market(market_norm)
            )
            dedup_hash = row.dedup_hash or build_dedup_hash(
                trade_date=row.trade_date,
                symbol=row.symbol,
                side=row.side,
                quantity=row.quantity,
                price=row.price,
                fee=row.fee,
                tax=row.tax,
                currency=currency_norm,
                source_line_number=row.source_line_number,
            )

            if row.trade_uid and repo.has_trade_uid(row.account_id, row.trade_uid):
                duplicate_count += 1
                continue
            if repo.has_trade_dedup_hash(row.account_id, dedup_hash):
                duplicate_count += 1
                continue

            if dry_run:
                if row.trade_uid and (row.account_id, row.trade_uid) in seen_trade_uids:
                    duplicate_count += 1
                    continue
                if (row.account_id, dedup_hash) in seen_dedup_hashes:
                    duplicate_count += 1
                    continue
                if row.trade_uid:
                    seen_trade_uids.add((row.account_id, row.trade_uid))
                seen_dedup_hashes.add((row.account_id, dedup_hash))
                inserted_count += 1
                continue

            if skip_oversell_check:
                with repo.portfolio_write_session() as session:
                    active_account = repo.get_account_in_session(
                        session=session,
                        account_id=row.account_id,
                        include_inactive=False,
                    )
                    if active_account is None:
                        raise ValueError(f"Active account not found: account_id={row.account_id}")
                    if row.trade_uid and repo.has_trade_uid_in_session(
                        session=session,
                        account_id=row.account_id,
                        trade_uid=row.trade_uid,
                    ):
                        duplicate_count += 1
                        continue
                    if repo.has_trade_dedup_hash_in_session(
                        session=session,
                        account_id=row.account_id,
                        dedup_hash=dedup_hash,
                    ):
                        duplicate_count += 1
                        continue
                    inserted = repo.add_trade_in_session(
                        session=session,
                        account_id=row.account_id,
                        trade_uid=row.trade_uid,
                        symbol=row.symbol,
                        market=market_norm,
                        currency=currency_norm,
                        trade_date=row.trade_date,
                        side=row.side,
                        quantity=row.quantity,
                        price=row.price,
                        fee=row.fee,
                        tax=row.tax,
                        note=row.note,
                        dedup_hash=dedup_hash,
                    )
                    inserted_ids.append(int(inserted.id))
            else:
                result = service.record_trade(
                    account_id=row.account_id,
                    symbol=row.symbol,
                    trade_date=row.trade_date,
                    side=row.side,
                    quantity=row.quantity,
                    price=row.price,
                    fee=row.fee,
                    tax=row.tax,
                    market=market_norm,
                    currency=currency_norm,
                    trade_uid=row.trade_uid,
                    dedup_hash=dedup_hash,
                    note=row.note,
                )
                inserted_ids.append(int(result["id"]))
            inserted_count += 1
        except (PortfolioConflictError, DuplicateTradeUidError, DuplicateTradeDedupHashError):
            duplicate_count += 1
        except PortfolioOversellError as exc:
            failed_count += 1
            errors.append(
                f"row {row.source_line_number} ({row.trade_date} {row.symbol} {row.side}): {exc} "
                "(re-run with --skip-oversell-check if importing partial history)"
            )
        except Exception as exc:
            failed_count += 1
            errors.append(f"row {row.source_line_number} ({row.trade_date} {row.symbol} {row.side}): {exc}")

    return {
        "total_count": len(ordered_rows),
        "inserted_count": inserted_count,
        "duplicate_count": duplicate_count,
        "failed_count": failed_count,
        "inserted_ids": inserted_ids,
        "errors": errors,
        "dry_run": dry_run,
    }


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Insert trade records from a CSV file into portfolio_trades."
    )
    parser.add_argument(
        "--file",
        required=True,
        type=Path,
        help="Path to the CSV file containing trade records.",
    )
    parser.add_argument(
        "--account-id",
        type=int,
        default=None,
        help="Default portfolio account_id when CSV rows do not include an account_id column.",
    )
    parser.add_argument(
        "--market",
        type=str,
        default=None,
        help="Optional market override (cn/hk/us/jp/kr/tw). Defaults to the account's market.",
    )
    parser.add_argument(
        "--currency",
        type=str,
        default=None,
        help="Optional currency override (e.g. CNY/HKD/USD). Defaults to market currency.",
    )
    parser.add_argument(
        "--note",
        type=str,
        default=DEFAULT_NOTE,
        help=f"Default note for rows without a note column (default: {DEFAULT_NOTE}).",
    )
    parser.add_argument(
        "--env-file",
        type=Path,
        default=DEFAULT_ENV_FILE,
        help=f"Path to env file containing DATABASE_URL (default: {DEFAULT_ENV_FILE}).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate and check duplicates without writing to the database.",
    )
    parser.add_argument(
        "--skip-oversell-check",
        action="store_true",
        help="Skip sell-quantity validation when importing partial historical trades.",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s",
    )
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    try:
        rows = parse_trade_csv(
            args.file,
            default_account_id=args.account_id,
            default_market=args.market,
            default_currency=args.currency,
            default_note=args.note,
        )
        if not rows:
            logger.info("No trade rows found in %s", args.file)
            return 0

        db_url = load_database_url(args.env_file)
        db_manager = DatabaseManager(db_url=db_url)
        repo = PortfolioRepository(db_manager=db_manager)
        service = PortfolioService(repo=repo)

        summary = insert_trades(
            rows,
            repo=repo,
            service=service,
            dry_run=args.dry_run,
            skip_oversell_check=args.skip_oversell_check,
        )
    except Exception as exc:
        logger.error("Failed to insert trade records: %s", exc)
        return 1

    mode_label = "DRY-RUN" if summary["dry_run"] else "COMMIT"
    logger.info(
        "[%s] total=%d inserted=%d duplicates=%d failed=%d",
        mode_label,
        summary["total_count"],
        summary["inserted_count"],
        summary["duplicate_count"],
        summary["failed_count"],
    )
    for err in summary["errors"]:
        logger.error("Insert error: %s", err)

    return 0 if summary["failed_count"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
