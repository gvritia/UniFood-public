"""Bounded read-only smoke load against the menu API."""

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from time import perf_counter
from urllib.request import urlopen


def request_once(url: str) -> float:
    started = perf_counter()
    with urlopen(url, timeout=10) as response:
        if response.status != 200:
            raise RuntimeError(f"HTTP {response.status}")
        response.read()
    return (perf_counter() - started) * 1000


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8080/api/menu/")
    parser.add_argument("--requests", type=int, default=50)
    parser.add_argument("--workers", type=int, default=5)
    args = parser.parse_args()
    if not 1 <= args.requests <= 500 or not 1 <= args.workers <= 20:
        parser.error("requests must be 1..500 and workers 1..20")

    durations = []
    errors = []
    with ThreadPoolExecutor(max_workers=args.workers) as executor:
        for future in as_completed([executor.submit(request_once, args.url) for _ in range(args.requests)]):
            try:
                durations.append(future.result())
            except Exception as exc:
                errors.append(str(exc))
    durations.sort()
    p95 = durations[max(0, int(len(durations) * 0.95) - 1)] if durations else 0
    print(f"requests={args.requests} ok={len(durations)} errors={len(errors)} p95_ms={p95:.1f}")
    if errors:
        print(f"first_error={errors[0]}")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
