"""rooman-vault CLI: secure, tenant-scoped command-line interface for Rooman Trust Vault."""

from __future__ import annotations

import argparse
import getpass
import json
import os
import stat
import sys
from pathlib import Path
from typing import Any

from rooman_vault_sdk import RoomanVaultClient, RoomanVaultError

DEFAULT_BASE_URL = "http://127.0.0.1:8000"


def _session_path() -> Path:
    return Path.home() / ".rooman-vault-session"


def _save_session(base_url: str, token: str) -> None:
    p = _session_path()
    p.write_text(json.dumps({"base_url": base_url, "token": token}), encoding="utf-8")
    try:
        os.chmod(p, stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        pass


def _load_session() -> tuple[str, str | None, str | None]:
    env_url = os.environ.get("ROOMAN_VAULT_URL", DEFAULT_BASE_URL)
    env_tok = os.environ.get("ROOMAN_VAULT_TOKEN")
    env_key = os.environ.get("ROOMAN_VAULT_API_KEY")
    if env_tok or env_key:
        return env_url, env_tok, env_key
    p = _session_path()
    if p.exists():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            return str(data.get("base_url") or env_url), data.get("token"), None
        except Exception:  # noqa: BLE001
            return env_url, None, None
    return env_url, None, None


def _build_client(args: argparse.Namespace) -> RoomanVaultClient:
    saved_url, tok, api_key = _load_session()
    url = getattr(args, "url", None) or saved_url
    return RoomanVaultClient(url, access_token=tok, api_key=api_key)


def _print_json(data: Any) -> None:
    print(json.dumps(data, indent=2))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="rooman-vault", description="Rooman Trust Vault CLI")
    parser.add_argument("--url", help="Rooman Trust API base URL")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_login = sub.add_parser("login", help="Authenticate interactively")
    p_login.add_argument("--email", required=True)
    p_login.add_argument("--totp", action="store_true", help="Prompt for TOTP code")

    sub.add_parser("logout", help="Revoke session and remove local session token")
    sub.add_parser("whoami", help="Show current identity and tenant")

    p_items = sub.add_parser("items", help="Manage Vault items")
    items_sub = p_items.add_subparsers(dest="items_cmd", required=True)
    p_list = items_sub.add_parser("list", help="List/search Vault metadata")
    p_list.add_argument("--search", default="")
    p_create = items_sub.add_parser("create", help="Create Vault credential (prompts secret)")
    p_create.add_argument("--kind", default="credential")
    p_create.add_argument("--name", required=True)
    p_create.add_argument("--description", default="")
    p_upd = items_sub.add_parser("update", help="Update item metadata")
    p_upd.add_argument("item_id")
    p_upd.add_argument("--name")
    p_upd.add_argument("--description")
    p_arch = items_sub.add_parser("archive", help="Archive Vault item")
    p_arch.add_argument("item_id")
    p_rev = items_sub.add_parser("reveal", help="Reveal secret (masked unless --unmask)")
    p_rev.add_argument("item_id")
    p_rev.add_argument("--justification", required=True)
    p_rev.add_argument("--unmask", action="store_true", help="Print plaintext secret")

    p_gen = sub.add_parser("generate-password", help="Generate policy-compliant password")
    p_gen.add_argument("--length", type=int, default=20)

    sub.add_parser("health", help="Inspect Vault credential health")

    p_keys = sub.add_parser("api-keys", help="Manage scoped service API keys")
    keys_sub = p_keys.add_subparsers(dest="keys_cmd", required=True)
    keys_sub.add_parser("list")
    p_kc = keys_sub.add_parser("create")
    p_kc.add_argument("--name", required=True)
    p_kc.add_argument("--scopes", required=True, help="Comma-separated scopes")
    p_kr = keys_sub.add_parser("revoke")
    p_kr.add_argument("key_id")

    sub.add_parser("devices", help="List registered devices")
    sub.add_parser("sessions", help="List active sessions")

    p_audit = sub.add_parser("audit", help="Audit verification and export")
    audit_sub = p_audit.add_subparsers(dest="audit_cmd", required=True)
    audit_sub.add_parser("verify-chain")
    p_exp = audit_sub.add_parser("export")
    p_exp.add_argument("--format", default="csv", choices=["csv", "pdf", "json", "cef"])
    p_exp.add_argument("--out", required=True)

    args = parser.parse_args(argv)
    client = _build_client(args)
    try:
        if args.cmd == "login":
            pw = getpass.getpass("Password: ")
            totp = getpass.getpass("TOTP Code: ") if args.totp else None
            res = client.login(args.email, pw, totp_code=totp)
            _save_session(client.base_url, res["access_token"])
            print(f"Authenticated to {client.base_url} (tenant={res['tenant_id']})")
            return 0
        if args.cmd == "logout":
            client.logout()
            p = _session_path()
            if p.exists():
                p.unlink()
            print("Logged out and cleared local session.")
            return 0
        if args.cmd == "whoami":
            _print_json(client.me())
            return 0
        if args.cmd == "items":
            if args.items_cmd == "list":
                items = client.list_items()
                q = args.search.strip().lower()
                if q:
                    items = [
                        it
                        for it in items
                        if q in (it.get("name") or "").lower()
                        or q in (it.get("description") or "").lower()
                    ]
                _print_json(items)
                return 0
            if args.items_cmd == "create":
                sec = getpass.getpass("Secret value: ")
                _print_json(
                    client.create_item(
                        kind=args.kind,
                        name=args.name,
                        secret_value=sec,
                        description=args.description or None,
                    )
                )
                return 0
            if args.items_cmd == "update":
                _print_json(
                    client.update_item_metadata(
                        args.item_id, name=args.name, description=args.description
                    )
                )
                return 0
            if args.items_cmd == "archive":
                _print_json(client.archive_item(args.item_id))
                return 0
            if args.items_cmd == "reveal":
                res = client.reveal_item(args.item_id, args.justification)
                out = dict(res)
                if not args.unmask:
                    out["secret"] = "•••••••••••• (pass --unmask to display)"
                _print_json(out)
                return 0
        if args.cmd == "generate-password":
            _print_json(client.generate_password(length=args.length))
            return 0
        if args.cmd == "health":
            _print_json(client.get_health())
            return 0
        if args.cmd == "api-keys":
            if args.keys_cmd == "list":
                _print_json(client.list_api_keys())
                return 0
            if args.keys_cmd == "create":
                scopes = [s.strip() for s in args.scopes.split(",") if s.strip()]
                _print_json(client.create_api_key(args.name, scopes))
                return 0
            if args.keys_cmd == "revoke":
                _print_json(client.revoke_api_key(args.key_id))
                return 0
        if args.cmd == "devices":
            _print_json(client.list_devices())
            return 0
        if args.cmd == "sessions":
            _print_json(client.list_sessions())
            return 0
        if args.cmd == "audit":
            if args.audit_cmd == "verify-chain":
                _print_json(client.verify_audit_chain())
                return 0
            if args.audit_cmd == "export":
                raw = client.export_audit_report(args.format)
                Path(args.out).write_bytes(raw)
                print(f"Exported {len(raw)} bytes to {args.out}")
                return 0
    except RoomanVaultError as exc:
        print(f"Error ({exc.status_code}): {exc}", file=sys.stderr)
        return 2
    finally:
        client.close()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
