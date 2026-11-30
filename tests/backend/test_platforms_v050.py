"""v0.5.0: lessons from other platforms (YouTube, Coursera, any HTML5 page, local files)."""
import pytest

from backend.notes import lesson_url, markdown_to_html, render_markdown

pytestmark = pytest.mark.anyio


def test_lesson_url_per_platform():
    assert lesson_url({"platform": "udemy", "url_path": "/course/x/learn/lecture/1"}, 65.9) == \
        "https://www.udemy.com/course/x/learn/lecture/1?start=65"
    assert lesson_url({"platform": "youtube", "url_path": "/watch?v=dQw4w9WgXcQ"}, 65) == \
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=65s"
    assert lesson_url({"platform": "coursera", "url_path": "/learn/ml/lecture/abc12"}, 65) == \
        "https://www.coursera.org/learn/ml/lecture/abc12"
    assert lesson_url({"platform": "web", "course_slug": "lms.example.edu", "url_path": "/v/42"}) == "https://lms.example.edu/v/42"
    assert lesson_url({"platform": "web", "course_slug": "127.0.0.1:17842", "url_path": "/v"}) == "http://127.0.0.1:17842/v"
    assert lesson_url({"platform": "web", "course_slug": "mock-course", "url_path": "/course/a/learn/lecture/1"}) is None
    assert lesson_url({"platform": "local", "course_slug": "local-files", "url_path": None}) is None
    assert lesson_url({"platform": "youtube", "url_path": "/feed"}) is None  # only watch pages


def _lesson(**kw):
    base = {"title": "L", "platform": "youtube", "course_slug": "youtube", "url_path": "/watch?v=dQw4w9WgXcQ",
            "duration_s": 60, "watch_seconds": 30, "segments": [{"start": 5.0, "en": "Hello.", "tr": None}], "user_notes": []}
    base.update(kw)
    return base


def test_markdown_and_html_links_only_for_known_platforms():
    content = {"title": "L", "summary": "", "key_points": [{"text": "Nokta", "t": 5.0}]}
    md = render_markdown(_lesson(), content, None)
    assert "[`00:05`](https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=5s)" in md
    html = markdown_to_html(md)
    assert 'href="https://www.youtube.com/watch?v=dQw4w9WgXcQ&amp;t=5s"' in html or \
           'href="https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=5s"' in html
    web = render_markdown(_lesson(platform="web", course_slug="lms.example.edu", url_path="/v/42"), content, None)
    assert "(https://lms.example.edu/v/42)" in web
    assert 'href="https://lms.example.edu' not in markdown_to_html(web)  # arbitrary sites are never links in HTML/PDF
    local = render_markdown(_lesson(platform="local", course_slug="local-files", url_path=None), content, None)
    assert "`[00:05]`" in local and "](" not in local.split("## Önemli noktalar")[1].split("\n")[2]


async def test_sessions_from_other_platforms_are_stored(api):
    for body in [
        {"platform": "youtube", "course_slug": "PL1234567890", "lesson_id": "dQw4w9WgXcQ", "url_path": "/watch?v=dQw4w9WgXcQ"},
        {"platform": "coursera", "course_slug": "machine-learning", "lesson_id": "abc12", "url_path": "/learn/machine-learning/lecture/abc12"},
        {"platform": "web", "course_slug": "127.0.0.1:17842", "lesson_id": "1a2b3c4d", "url_path": "/html5/index.html"},
        {"platform": "local", "course_slug": "local-files", "lesson_id": "deadbeef", "lesson_title": "ders.mp4"},
    ]:
        r = await api.post("/api/library/session", json=dict(body, segments=[{"start": 1.0, "end": 2.0, "en": "Hi.", "tr": "Selam."}]))
        assert r.status_code == 200, (body, r.text)
    lessons = {(x["platform"], x["external_id"]) for x in (await api.get("/api/library/lessons")).json()["lessons"]}
    assert {("youtube", "dQw4w9WgXcQ"), ("coursera", "abc12"), ("web", "1a2b3c4d"), ("local", "deadbeef")} <= lessons
    bad = {"platform": "web", "course_slug": "x", "lesson_id": "1", "url_path": "javascript:alert(1)"}
    assert (await api.post("/api/library/session", json=bad)).status_code == 422
