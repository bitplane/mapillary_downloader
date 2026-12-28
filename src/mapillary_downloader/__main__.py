"""CLI entry point."""

import argparse
import errno
import logging
import os
import sys
from importlib.metadata import version
from mapillary_downloader.client import MapillaryClient
from mapillary_downloader.downloader import InsufficientSpaceError, MapillaryDownloader, clean_log_only_dirs
from mapillary_downloader.ia_stats import show_stats
from mapillary_downloader.limits import DownloadLimits, parse_size
from mapillary_downloader.logging_config import setup_logging
from mapillary_downloader.webp_converter import check_cwebp_available


def main():
    """Main CLI entry point."""
    # Set up logging
    logger = setup_logging()

    parser = argparse.ArgumentParser(description="Download your Mapillary data before it's gone")
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {version('mapillary-downloader')}",
    )
    parser.add_argument(
        "--token",
        default=os.environ.get("MAPILLARY_TOKEN"),
        help="Mapillary API access token (or set MAPILLARY_TOKEN env var)",
    )
    parser.add_argument("usernames", nargs="*", help="Mapillary username(s) to download")
    parser.add_argument("--output", default="./mapillary_data", help="Output directory (default: ./mapillary_data)")
    parser.add_argument(
        "--quality",
        choices=["256", "1024", "2048", "original"],
        default="original",
        help="Image quality to download (default: original)",
    )
    parser.add_argument("--bbox", help="Bounding box: west,south,east,north")
    parser.add_argument(
        "--no-webp",
        action="store_true",
        help="Don't convert to WebP (WebP conversion is enabled by default, saves ~70%% disk space)",
    )
    parser.add_argument(
        "--max-workers",
        type=int,
        default=os.cpu_count() or 8,
        help=f"Maximum number of parallel workers (default: CPU count = {os.cpu_count() or 8})",
    )
    parser.add_argument(
        "--max-size",
        default="900GB",
        help="Approximate output batch size limit, or 'none' for old unbounded behavior (default: 900GB)",
    )
    parser.add_argument(
        "--min-free-space",
        default="50GB",
        help="Stop without finalizing if free disk space drops below this, or 'none' to disable (default: 50GB)",
    )
    parser.add_argument(
        "--max-images",
        type=int,
        help="Approximate output batch image limit (default: none)",
    )
    parser.add_argument(
        "--no-tar",
        action="store_true",
        help="Don't tar sequence directories (keep individual files)",
    )
    parser.add_argument(
        "--no-check-ia",
        action="store_true",
        help="Don't check if collection exists on Internet Archive before downloading",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Enable debug logging (EXIF data, API responses, etc.)",
    )
    parser.add_argument(
        "--stats",
        action="store_true",
        help="Show statistics of collections on archive.org and exit",
    )
    parser.add_argument(
        "--clean-up",
        action="store_true",
        help="Remove cache directories that contain only log files and exit",
    )

    args = parser.parse_args()

    # Handle --stats early (before token check)
    if args.stats:
        show_stats()
        sys.exit(0)

    # Handle --clean-up early (before token check)
    if args.clean_up:
        clean_log_only_dirs()
        sys.exit(0)

    # Set debug logging level if requested
    if args.debug:
        logging.getLogger("mapillary_downloader").setLevel(logging.DEBUG)
        logger.debug("Debug logging enabled")

    # Check for usernames (required unless using --stats)
    if not args.usernames:
        logger.error("Error: At least one username is required")
        sys.exit(1)

    # Check for token
    if not args.token:
        logger.error("Error: Mapillary API token required. Use --token or set MAPILLARY_TOKEN environment variable")
        sys.exit(1)

    bbox = None
    if args.bbox:
        try:
            bbox = [float(x) for x in args.bbox.split(",")]
            if len(bbox) != 4:
                raise ValueError
        except ValueError:
            logger.error("Error: bbox must be four comma-separated numbers")
            sys.exit(1)

    try:
        limits = DownloadLimits(
            max_size_bytes=parse_size(args.max_size),
            min_free_space_bytes=parse_size(args.min_free_space),
            max_images=args.max_images,
        )
    except ValueError as e:
        logger.error("Error: %s", e)
        sys.exit(1)

    # WebP is enabled by default, disabled with --no-webp
    convert_webp = not args.no_webp

    # Check for cwebp binary if WebP conversion is enabled
    if convert_webp:
        if not check_cwebp_available():
            logger.error(
                "Error: cwebp binary not found. Install webp package (e.g., apt install webp) or use --no-webp"
            )
            sys.exit(1)
        logger.info("WebP conversion enabled - images will be converted after download")

    try:
        client = MapillaryClient(args.token)

        # Process each username
        failed_users = []
        total_users = len(args.usernames)
        for i, username in enumerate(args.usernames, 1):
            logger.info("")
            logger.info("=" * 60)
            logger.info(f"Processing user: {username} ({i}/{total_users})")
            logger.info("=" * 60)
            logger.info("")

            try:
                downloader = MapillaryDownloader(
                    client,
                    args.output,
                    username,
                    args.quality,
                    max_workers=args.max_workers,
                    tar_sequences=not args.no_tar,
                    convert_webp=convert_webp,
                    check_ia=not args.no_check_ia,
                    limits=limits,
                )
                downloader.download_user_data(bbox=bbox)
            except Exception as e:
                logger.error(f"Failed to process {username}: {e}")
                failed_users.append(username)
                if isinstance(e, InsufficientSpaceError) or (isinstance(e, OSError) and e.errno == errno.ENOSPC):
                    logger.error("Stopping the download queue because disk space is exhausted")
                    break

        if failed_users:
            logger.error(f"Failed users: {', '.join(failed_users)}")
            sys.exit(1)

    except KeyboardInterrupt:
        logger.info("\nInterrupted by user")
        sys.exit(1)
    except Exception as e:
        logger.error(f"Error: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
