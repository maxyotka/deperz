"""CLI-интерфейс deperz для обезличивания и восстановления текстов (152-ФЗ / Приказ РКН № 140)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .compliance import AuditLog, Vault
from .core import Deperz


def _read_text(path: str | None) -> str:
    if path is None or path == "-":
        return sys.stdin.read()
    return Path(path).read_text(encoding="utf-8")


def _write_text(path: str | None, text: str) -> None:
    if path is None or path == "-":
        sys.stdout.write(text)
    else:
        out = Path(path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")


def _load_json_dict(path: str | None) -> dict | None:
    if not path:
        return None
    return json.loads(Path(path).read_text(encoding="utf-8"))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="deperz",
        description="Reversible PII de-identification for LLM workflows (152-FZ / RKN Order No. 140).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    tok = sub.add_parser("tokenize", help="De-identify text and save isolated Vault.")
    tok.add_argument("-i", "--input", default="-", help="Input text file (default: stdin)")
    tok.add_argument("-o", "--output", default="-", help="Output de-identified text file (default: stdout)")
    tok.add_argument("--vault", required=True, help="Path to save isolated Vault (JSON or encrypted .dpzv)")
    tok.add_argument("--mode", choices=("id", "surrogate"), default="id", help="RKN-140 mode: id or surrogate")
    tok.add_argument("--use-ner", action="store_true", help="Enable Natasha NER detector")
    tok.add_argument("--dict", dest="dict_path", help="Path to JSON dictionary {PER: [...], ORG: [...]}")
    tok.add_argument("--custom", dest="custom_path", help="Path to JSON custom replacements {orig: fake}")
    tok.add_argument("--seed", type=int, default=None, help="Deterministic seed for surrogate mode")
    tok.add_argument("--passphrase", default=None, help="Encrypt Vault with authenticated passphrase")
    tok.add_argument("--ttl", type=int, default=None, help="Vault TTL in seconds")
    tok.add_argument("--audit-log", dest="audit_log", default=None, help="Append JSONL audit record (no raw PII)")
    tok.add_argument("--policy-id", default="default", help="Policy identifier for audit log")

    detok = sub.add_parser("detokenize", help="Restore original PII from de-identified text using Vault.")
    detok.add_argument("-i", "--input", default="-", help="Input de-identified text file (default: stdin)")
    detok.add_argument("-o", "--output", default="-", help="Output restored text file (default: stdout)")
    detok.add_argument("--vault", required=True, help="Path to saved Vault")
    detok.add_argument("--passphrase", default=None, help="Passphrase if Vault is encrypted")
    detok.add_argument("--morph", action="store_true", help="Enable Russian case inflection on restore")
    detok.add_argument("--audit-log", dest="audit_log", default=None, help="Append JSONL audit record")
    detok.add_argument("--policy-id", default="default", help="Policy identifier for audit log")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    audit = AuditLog(path=args.audit_log) if args.audit_log else None

    if args.command == "tokenize":
        text = _read_text(args.input)
        d = Deperz(
            dictionary=_load_json_dict(args.dict_path),
            use_ner=args.use_ner,
            mode=args.mode,
            custom_replacements=_load_json_dict(args.custom_path),
            seed=args.seed,
            audit_log=audit,
            policy_id=args.policy_id,
            ttl_seconds=args.ttl,
        )
        anon, vault, _ = d.tokenize_vault(text)
        _write_text(args.output, anon)

        vault_path = Path(args.vault)
        vault_path.parent.mkdir(parents=True, exist_ok=True)
        if args.passphrase:
            vault_path.write_bytes(vault.encrypt(args.passphrase))
        else:
            vault_path.write_text(vault.to_json(), encoding="utf-8")
        return 0

    if args.command == "detokenize":
        text = _read_text(args.input)
        vault_path = Path(args.vault)
        if args.passphrase:
            vault = Vault.decrypt(vault_path.read_bytes(), args.passphrase)
        else:
            vault = Vault.from_json(vault_path.read_text(encoding="utf-8"))
        d = Deperz(audit_log=audit, policy_id=args.policy_id)
        restored = d.detokenize(text, vault, morph=args.morph)
        _write_text(args.output, restored)
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
