"""Extract clean text from public webpages and YouTube video transcripts."""
from html import unescape
from html.parser import HTMLParser
import ipaddress
import json
import re
import socket
from urllib.parse import parse_qs, urljoin, urlparse
import xml.etree.ElementTree as ET

import httpx

_BROWSER_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)
_APP_USER_AGENT = (
    "AIKnowledgeAssistant/1.0 "
    "(https://github.com/das-nishant/ai-knowledge-assistant; support@example.com)"
)
_TIMEOUT_SECONDS = 15.0
_MAX_FETCH_BYTES = 5 * 1024 * 1024  # 5 MB HTML cap
_SKIP_TAGS = {
    "script", "style", "noscript", "svg", "nav", "footer", "header",
    "aside", "select", "option", "textarea", "button", "template", "iframe", "dialog",
}
_BLOCK_TAGS = {
    "p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6",
    "section", "article", "blockquote", "pre", "dt", "dd", "caption", "figcaption",
}
_CELL_TAGS = {"td", "th"}
_MAIN_TAGS = {"main", "article"}


class _ReadableHTMLParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self._skip_depth = 0
        self._main_depth = 0
        self._in_title = False
        self.title_parts: list[str] = []
        self.description: str = ""
        self.text_parts: list[str] = []
        self.main_parts: list[str] = []

    def _append(self, chunk: str):
        self.text_parts.append(chunk)
        if self._main_depth > 0:
            self.main_parts.append(chunk)

    def handle_starttag(self, tag: str, attrs):
        tag = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if tag == "meta" and not self.description:
            name = (attr_map.get("name") or attr_map.get("property") or "").lower()
            if name in {"description", "og:description", "twitter:description"}:
                content = _clean_text(unescape(attr_map.get("content", "")))
                if content:
                    self.description = content
            return

        if tag in _SKIP_TAGS:
            self._skip_depth += 1
        elif self._skip_depth == 0:
            if tag in _MAIN_TAGS:
                self._main_depth += 1
            if tag == "title":
                self._in_title = True
            elif tag in _BLOCK_TAGS:
                self._append("\n")
            elif tag in _CELL_TAGS:
                self._append(" ")

    def handle_endtag(self, tag: str):
        tag = tag.lower()
        if tag in _SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
        elif tag == "title":
            self._in_title = False
        elif self._skip_depth == 0:
            if tag in _BLOCK_TAGS:
                self._append("\n")
            elif tag in _CELL_TAGS:
                self._append(" | ")
            if tag in _MAIN_TAGS and self._main_depth > 0:
                self._main_depth -= 1

    def handle_data(self, data: str):
        if self._skip_depth > 0:
            return
        if self._in_title:
            self.title_parts.append(data)
        else:
            self._append(data)


def _validate_public_url(raw_url: str) -> str:
    url = (raw_url or "").strip()
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc or not parsed.hostname:
        raise ValueError("Please enter a valid http:// or https:// URL.")

    hostname = parsed.hostname.lower()
    if hostname in {"localhost", "127.0.0.1", "::1"} or hostname.endswith(".local"):
        raise ValueError("Local or private network URLs are not allowed.")

    try:
        infos = socket.getaddrinfo(hostname, None)
    except socket.gaierror as exc:
        raise ValueError("Could not resolve the website hostname.") from exc

    for info in infos:
        ip_str = info[4][0]
        try:
            ip = ipaddress.ip_address(ip_str)
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
                raise ValueError("Local or private network URLs are not allowed.")
        except ValueError as exc:
            if "not allowed" in str(exc):
                raise
    return url


def extract_youtube_video_id(url: str) -> str | None:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if host in {"youtu.be", "www.youtu.be"}:
        vid = parsed.path.strip("/").split("/")[0]
        return vid or None
    if host in {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}:
        if parsed.path == "/watch":
            return parse_qs(parsed.query).get("v", [None])[0]
        parts = [p for p in parsed.path.split("/") if p]
        if len(parts) >= 2 and parts[0] in {"shorts", "embed", "live"}:
            return parts[1]
    return None


def _clean_text(text: str) -> str:
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n[ \t]+", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _safe_doc_title(title: str, fallback: str) -> str:
    cleaned = re.sub(r"[\\/:*?\"<>|\r\n]+", " ", title or "").strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    if not cleaned:
        cleaned = fallback
    return f"{cleaned[:100]}.txt"


_MAX_REDIRECTS = 5


def _read_response(client: httpx.Client, method: str, url: str, **kwargs) -> httpx.Response:
    # Ask for identity encoding so the transport cannot expand data before
    # the application gets a chance to enforce the byte budget.
    with client.stream(method, url, headers={"Accept-Encoding": "identity"}, **kwargs) as response:
        if not response.is_success:
            return response  # Callers only need status and headers for redirects/errors.
        encoding = response.headers.get("content-encoding", "identity").lower()
        if encoding != "identity":
            raise ValueError("Website requires an unsupported compressed response.")
        data = bytearray()
        for block in response.iter_bytes():
            if len(data) + len(block) > _MAX_FETCH_BYTES:
                raise ValueError("Webpage is too large to ingest (exceeds 5 MB).")
            data.extend(block)
        return httpx.Response(response.status_code, headers=response.headers,
                              content=bytes(data), request=response.request)


def _get_with_safe_redirects(client: httpx.Client, url: str) -> httpx.Response:
    current_url = url
    for _ in range(_MAX_REDIRECTS + 1):
        resp = _read_response(client, "GET", current_url)
        if resp.is_redirect:
            location = resp.headers.get("location")
            if not location:
                return resp
            next_url = urljoin(current_url, location)
            current_url = _validate_public_url(next_url)
            continue
        return resp
    raise ValueError("Too many redirects while fetching URL.")


def _fetch_text_content(url: str, *, prefer_browser: bool = False) -> str:
    user_agents = (
        (_BROWSER_USER_AGENT, _APP_USER_AGENT)
        if prefer_browser
        else (_APP_USER_AGENT, _BROWSER_USER_AGENT)
    )
    last_status_exc: httpx.HTTPStatusError | None = None
    for idx, user_agent in enumerate(user_agents):
        headers = {
            "User-Agent": user_agent,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/json;q=0.8,*/*;q=0.7",
            "Accept-Language": "en-US,en;q=0.9",
        }
        cookies = {"CONSENT": "YES+cb"} if prefer_browser else None
        try:
            with httpx.Client(
                timeout=_TIMEOUT_SECONDS,
                follow_redirects=False,
                headers=headers,
                cookies=cookies,
            ) as client:
                resp = _get_with_safe_redirects(client, url)
                if resp.status_code == 403 and idx == 0:
                    last_status_exc = httpx.HTTPStatusError(
                        "403 Forbidden", request=resp.request, response=resp
                    )
                    continue
                resp.raise_for_status()
                content_type = resp.headers.get("content-type", "").lower()
                if content_type and not any(t in content_type for t in ("text/", "html", "xml", "json")):
                    raise ValueError(f"Unsupported URL content type: {content_type}")
                return resp.text
        except httpx.HTTPStatusError as exc:
            last_status_exc = exc
            if exc.response.status_code == 403 and idx == 0:
                continue
            raise ValueError(f"Website returned HTTP {exc.response.status_code}.") from exc
        except httpx.RequestError as exc:
            raise ValueError(f"Could not connect to website: {type(exc).__name__}.") from exc

    code = last_status_exc.response.status_code if last_status_exc else 403
    raise ValueError(f"Website blocked automated access (HTTP {code}).")


def _try_wikipedia_api(url: str) -> tuple[str, str] | None:
    """Use the official MediaWiki extracts API for wikipedia.org article URLs."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if not host.endswith("wikipedia.org") or not parsed.path.startswith("/wiki/"):
        return None
    title_slug = parsed.path[len("/wiki/"):].strip("/")
    if not title_slug or ":" in title_slug:
        return None

    api_url = (
        f"https://{host}/w/api.php?action=query&prop=extracts"
        f"&explaintext=1&redirects=1&format=json&titles={title_slug}"
    )
    raw_json = _fetch_text_content(api_url)
    data = json.loads(raw_json)
    pages = data.get("query", {}).get("pages", {})
    for page in pages.values():
        extract = (page.get("extract") or "").strip()
        page_title = page.get("title") or title_slug.replace("_", " ")
        if extract:
            header = f"Source URL: {url}\nTitle: {page_title}\n\n"
            return _safe_doc_title(page_title, "wikipedia"), header + extract
    return None


def _extract_json_object_after(html: str, pattern: str) -> dict:
    """Decode a full JSON object starting after a JS variable assignment."""
    match = re.search(pattern, html)
    if not match:
        raise ValueError("Could not read YouTube video metadata.")
    start_idx = html.find("{", match.end() - 1)
    if start_idx == -1:
        raise ValueError("Could not read YouTube video metadata.")
    try:
        data, _ = json.JSONDecoder().raw_decode(html, start_idx)
    except json.JSONDecodeError as exc:
        raise ValueError("Could not parse YouTube video metadata.") from exc
    if not isinstance(data, dict):
        raise ValueError("Could not parse YouTube video metadata.")
    return data


def _fetch_youtube_player_innertube(html: str, video_id: str) -> dict:
    key_match = re.search(r'"INNERTUBE_API_KEY":"([^"]+)"', html)
    if not key_match:
        return {}
    api_key = key_match.group(1)
    api_url = f"https://www.youtube.com/youtubei/v1/player?key={api_key}"
    payload = {
        "context": {
            "client": {
                "clientName": "ANDROID",
                "clientVersion": "20.10.38",
                "hl": "en",
            }
        },
        "videoId": video_id,
    }
    try:
        with httpx.Client(
            timeout=_TIMEOUT_SECONDS,
            headers={"User-Agent": _BROWSER_USER_AGENT, "Content-Type": "application/json"},
        ) as client:
            resp = _read_response(client, "POST", api_url, json=payload)
            resp.raise_for_status()
            data = resp.json()
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _fetch_youtube_tracks_innertube(html: str, video_id: str) -> list[dict]:
    data = _fetch_youtube_player_innertube(html, video_id)
    return (
        data.get("captions", {})
        .get("playerCaptionsTracklistRenderer", {})
        .get("captionTracks", [])
    )


def _format_duration(seconds_raw: str | int | None) -> str:
    try:
        total = int(seconds_raw or 0)
    except (ValueError, TypeError):
        return ""
    if total <= 0:
        return ""
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


def _format_transcript_paragraphs(lines: list[str], target_chars: int = 550) -> str:
    """Group short caption fragments into smooth readable paragraphs."""
    paragraphs: list[str] = []
    current: list[str] = []
    current_len = 0
    for raw in lines:
        cleaned = re.sub(r"\s+", " ", raw).strip()
        if not cleaned:
            continue
        current.append(cleaned)
        current_len += len(cleaned) + 1
        ends_sentence = cleaned.endswith((".", "?", "!"))
        if current_len >= target_chars or (current_len >= 280 and ends_sentence):
            paragraphs.append(" ".join(current))
            current = []
            current_len = 0
    if current:
        paragraphs.append(" ".join(current))
    return "\n\n".join(paragraphs)


def _extract_youtube_transcript(url: str, video_id: str) -> tuple[str, str]:
    watch_url = f"https://www.youtube.com/watch?v={video_id}"
    html = _fetch_text_content(watch_url, prefer_browser=True)

    title_match = re.search(r"<title>(.*?)</title>", html, re.IGNORECASE | re.DOTALL)
    raw_title = unescape(title_match.group(1)).replace(" - YouTube", "").strip() if title_match else f"YouTube_{video_id}"

    innertube_data = _fetch_youtube_player_innertube(html, video_id)
    tracks = (
        innertube_data.get("captions", {})
        .get("playerCaptionsTracklistRenderer", {})
        .get("captionTracks", [])
    )
    video_details = innertube_data.get("videoDetails") or {}

    if not tracks or not video_details:
        try:
            player_data = _extract_json_object_after(html, r"ytInitialPlayerResponse\s*=\s*\{")
        except ValueError:
            if not tracks:
                raise
            player_data = {}
        if not tracks:
            tracks = (
                player_data.get("captions", {})
                .get("playerCaptionsTracklistRenderer", {})
                .get("captionTracks", [])
            )
        if not video_details:
            video_details = player_data.get("videoDetails") or {}

    if not tracks:
        raise ValueError("No captions or transcript available for this YouTube video.")

    preferred = next(
        (t for t in tracks if t.get("languageCode", "").startswith("en") and t.get("kind") != "asr"),
        None,
    ) or next(
        (t for t in tracks if t.get("languageCode", "").startswith("en")),
        tracks[0],
    )
    base_url = preferred.get("baseUrl")
    if not base_url:
        raise ValueError("YouTube caption track URL is missing.")

    transcript_xml = _fetch_text_content(_validate_public_url(base_url), prefer_browser=True)
    if not transcript_xml.strip():
        raise ValueError("YouTube returned an empty transcript for this video.")
    try:
        root = ET.fromstring(transcript_xml)
    except ET.ParseError as exc:
        raise ValueError("Could not parse YouTube transcript data.") from exc

    lines = [
        unescape("".join(node.itertext())).strip()
        for node in list(root.iter("text")) or list(root.iter("p"))
    ]
    transcript = _format_transcript_paragraphs(lines)
    if not transcript.strip():
        raise ValueError("YouTube transcript was empty.")

    title = (video_details.get("title") or raw_title).strip()
    channel = (video_details.get("author") or "").strip()
    duration = _format_duration(video_details.get("lengthSeconds"))
    description = _clean_text(video_details.get("shortDescription") or "")

    header_lines = [f"Source URL: {url}", f"Video Title: {title}"]
    if channel:
        header_lines.append(f"Channel: {channel}")
    if duration:
        header_lines.append(f"Duration: {duration}")
    if description:
        header_lines.append(f"Video Description:\n{description[:2000]}")
    header = "\n".join(header_lines) + "\n\nTranscript:\n"
    return _safe_doc_title(f"YouTube - {title}", f"YouTube_{video_id}"), header + transcript


def extract_webpage_text(html: str, url: str) -> tuple[str, str]:
    parser = _ReadableHTMLParser()
    parser.feed(html)
    raw_title = _clean_text("".join(parser.title_parts))
    main_text = _clean_text("".join(parser.main_parts))
    full_text = _clean_text("".join(parser.text_parts))
    body_text = main_text if len(main_text) >= 200 else full_text
    if not body_text:
        raise ValueError("No readable text content found on this webpage.")

    parsed = urlparse(url)
    fallback_name = parsed.hostname or "webpage"
    header_lines = [f"Source URL: {url}", f"Title: {raw_title or fallback_name}"]
    if parser.description:
        header_lines.append(f"Description: {parser.description}")
    header = "\n".join(header_lines) + "\n\n"
    return _safe_doc_title(raw_title, fallback_name), header + body_text


def fetch_url_document(raw_url: str) -> tuple[str, str]:
    """Fetch a public webpage or YouTube video transcript and return (filename, text)."""
    url = _validate_public_url(raw_url)
    video_id = extract_youtube_video_id(url)
    if video_id:
        return _extract_youtube_transcript(url, video_id)
    try:
        wiki_doc = _try_wikipedia_api(url)
        if wiki_doc is not None:
            return wiki_doc
    except Exception:
        pass
    html = _fetch_text_content(url)
    return extract_webpage_text(html, url)
