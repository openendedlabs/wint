"""One browser lifecycle per call. Parent kills on timeout and bounds stdout."""
import asyncio
import contextlib
import json
import sys
from crawl4ai import AsyncWebCrawler, BrowserConfig, CrawlerRunConfig


async def extract(url):
    async with AsyncWebCrawler(config=BrowserConfig(headless=True, verbose=False)) as crawler:
        result = await crawler.arun(url=url, config=CrawlerRunConfig(page_timeout=20000, verbose=False))
        if not result.success:
            raise RuntimeError("Local extraction failed")
        text = result.markdown.raw_markdown if hasattr(result.markdown, 'raw_markdown') else str(result.markdown)
        return {"url": result.url, "statusCode": result.status_code or 200,
                "body": {"kind": "text", "content": text[:200000]}, "truncated": len(text) > 200000}


if __name__ == '__main__':
    try:
        # Crawl4AI/Chromium diagnostics cannot corrupt the JSON protocol.
        with contextlib.redirect_stdout(sys.stderr):
            value = asyncio.run(asyncio.wait_for(extract(sys.argv[1]), timeout=23))
        print(json.dumps(value))
    except Exception:
        print('Local extraction failed', file=sys.stderr)
        sys.exit(1)
