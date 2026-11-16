"""Command line: python -m app.cli <command>   (run it from the suppliersearch folder)"""
import argparse
import sys

from . import leads, qco, registry
from .db import init_db


def _utf8() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def main(argv: list[str] | None = None) -> int:
    _utf8()
    p = argparse.ArgumentParser(prog="suppliersearch")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init", help="create the database")
    sub.add_parser("stats", help="row counts of the saved tables")

    ld = sub.add_parser("load", help="load a CSV/PDF into a table")
    ld.add_argument("kind", choices=["nabcb", "nabl", "qco", "leads", "mca", "epc"])
    ld.add_argument("path")
    ld.add_argument("--state")
    ld.add_argument("--city")
    ld.add_argument("--keywords", default="", help="comma separated, for the mca filter")

    rf = sub.add_parser("refresh", help="re-read the NABCB and BIS tables from their official pages")
    rf.add_argument("kind", nargs="?", default="all", choices=["all", "nabcb", "bis"])

    rn = sub.add_parser("run", help="run the whole pipeline for a request")
    rn.add_argument("text", help='e.g. "steel rods in Vadodara"')
    rn.add_argument("--mode", choices=["strict", "rank", "any"], default="strict")

    ie = sub.add_parser("iaf-export", help="write suppliers as a CSV for IAF's Import Company Data")
    ie.add_argument("run_id", type=int, nargs="?", default=None, help="one run (default: every saved supplier)")
    ie.add_argument("--out", default=None, help="file to write (default: print)")

    ii = sub.add_parser("iaf-import", help="read a Companies list exported from IAF CertSearch")
    ii.add_argument("path")
    ii.add_argument("--run", type=int, default=None, help="re-rank this run afterwards")

    sv = sub.add_parser("serve", help="start the API")
    sv.add_argument("--host", default="127.0.0.1")
    sv.add_argument("--port", type=int, default=8000)

    args = p.parse_args(argv)
    init_db()

    if args.cmd == "init":
        print("database ready")
    elif args.cmd == "stats":
        print(registry.stats())
    elif args.cmd == "load":
        if args.kind == "nabcb":
            n = registry.load_nabcb(args.path)
        elif args.kind == "nabl":
            n = registry.load_nabl(args.path)
        elif args.kind == "qco":
            n = qco.load_qco(args.path)
        elif args.kind == "leads":
            n = leads.load_leads_csv(args.path)
        elif args.kind == "epc":
            n = leads.load_epc_pdf(args.path)
        else:
            kws = tuple(k.strip() for k in args.keywords.split(",") if k.strip())
            n = leads.load_mca_csv(args.path, args.state, args.city, kws)
        print(f"loaded {n} row(s) into {args.kind}")
    elif args.cmd == "refresh":
        from .sources.refresh import refresh
        from .sources.tables import SourceError

        try:
            for result in refresh(args.kind):
                print(result)
        except SourceError as e:
            print(f"refresh failed: {e}")
            return 1
    elif args.cmd == "run":
        from .agents.graph import run_pipeline
        from .orders import clarifying_question, parse_order
        from .results import build_results, render_text
        from .runs import create_run

        order = parse_order(args.text, args.mode)
        question = clarifying_question(order)
        if question:
            print(question)
            return 1
        run_id = create_run(args.text, order.model_dump())
        run_pipeline(run_id)
        print(render_text(build_results(run_id)))
    elif args.cmd == "iaf-export":
        from .iaf_bulk import export_companies

        text = export_companies(args.run_id)
        if args.out:
            with open(args.out, "w", encoding="utf-8", newline="") as f:
                f.write(text)
            print(f"wrote {args.out}")
        else:
            print(text)
    elif args.cmd == "iaf-import":
        from .agents.graph import refinalize
        from .iaf_bulk import apply_export

        with open(args.path, encoding="utf-8-sig", errors="replace") as f:
            print(apply_export(f.read()))
        if args.run:
            refinalize(args.run)
    elif args.cmd == "serve":
        import uvicorn

        uvicorn.run("app.main:app", host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
