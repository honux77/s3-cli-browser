import argparse

from . import __version__


def main() -> None:
    ap = argparse.ArgumentParser(prog="hc", description="Two-panel S3 / local file commander")
    ap.add_argument("left", nargs="?", default=None,
                    help="folder (or s3://bucket/prefix) to open in both panels "
                         "(default: restore the panels from the last exit)")
    ap.add_argument("right", nargs="?", default=None, help="open this in the right panel instead")
    ap.add_argument("--no-restore", action="store_true",
                    help="start in the current directory instead of the last location")
    ap.add_argument("--profile", help="AWS profile name")
    ap.add_argument("--region", help="AWS region")
    ap.add_argument("--endpoint-url", help="custom S3 endpoint (MinIO, LocalStack, R2 …)")
    ap.add_argument("--version", action="version", version=__version__)
    args = ap.parse_args()

    from .app import CommanderApp

    CommanderApp(args.left, args.right, profile=args.profile, region=args.region,
                 endpoint_url=args.endpoint_url, restore=not args.no_restore).run()


if __name__ == "__main__":
    main()
