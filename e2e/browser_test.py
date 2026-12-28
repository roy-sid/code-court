"""Three rounds in a real Chromium with a fake microphone. See README.md."""

import re
import sys

from playwright.sync_api import expect, sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:4173"
REPO = "https://github.com/o/r"


def drop_next_response(page, pattern):
    """The backend handles the request, but the browser never gets the reply."""
    def handler(route):
        route.fetch()
        route.abort()
    page.route(pattern, handler, times=1)


def button(page, name):
    return page.get_by_role("button", name=re.compile(name))


def open_trial(page):
    page.goto(URL)
    button(page, "english").click()
    page.get_by_label("Public GitHub repository URL").fill(REPO)
    button(page, "Open trial").click()


def record(page):
    button(page, "Open microphone|Record again").click()
    button(page, "Start recording").click()
    page.wait_for_timeout(1200)
    expect(page.get_by_test_id("timer")).to_be_visible()
    button(page, "Stop recording").click()


with sync_playwright() as p:
    browser = p.chromium.launch(args=[
        "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
        "--autoplay-policy=no-user-gesture-required",
    ])
    page = browser.new_page(viewport={"width": 390, "height": 844})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    spoken = []
    page.on("response", lambda r: "/voice/synthesize" in r.url and spoken.append(r.status))

    # Start over while the repository is still loading (no header button yet).
    held = []
    page.route("**/api/v1/trials", lambda route: held.append(route), times=1)
    open_trial(page)
    button(page, "Start over").click()
    expect(button(page, "Open trial")).to_be_enabled()
    held[0].abort()
    print("PASS reset while the repository is loading")

    # Reset while the question is loading; the late reply must be ignored.
    open_trial(page)
    page.get_by_role("banner").get_by_role("button", name="Start over").click()
    page.wait_for_timeout(2500)
    expect(page.get_by_label("Public GitHub repository URL")).to_be_visible()
    print("PASS reset while loading, stale response ignored")

    # Round 1: lost question response, then voice.
    drop_next_response(page, "**/question")
    open_trial(page)
    expect(page.get_by_text("No connection to the court")).to_be_visible()
    button(page, "Try again").click()
    expect(page.get_by_text("Round 1 of 3").first).to_be_visible()
    button(page, "Play question").click()
    record(page)
    answer = page.locator("#answer")
    expect(answer).to_have_value("It raises ValueError for a low value.")
    answer.fill("It raises ValueError when the value is low.")
    button(page, "Confirm and submit").click()
    expect(page.get_by_text("100 out of 100")).to_be_visible()
    button(page, "Play verdict").click()
    print("PASS lost question recovered; record, transcribe, edit, confirm, verdict")

    # Round 2: transcription fails once, typed fallback.
    button(page, "Next round").click()
    expect(page.get_by_text("Round 2 of 3").first).to_be_visible()
    record(page)
    expect(page.get_by_text("Transcription failed")).to_be_visible()
    button(page, "Type your answer instead").click()
    page.locator("#answer").fill("Typed: it raises ValueError.")
    button(page, "Submit answer").click()
    expect(page.get_by_text("100 out of 100")).to_be_visible()
    print("PASS transcription failure, typed fallback")

    # Round 3: the final verdict response is lost.
    button(page, "Next round").click()
    expect(page.get_by_text("Round 3 of 3").first).to_be_visible()
    button(page, "Type your answer instead").click()
    page.locator("#answer").fill("It raises ValueError.")
    drop_next_response(page, "**/answer")
    button(page, "Submit answer").click()
    expect(page.get_by_text("No connection to the court")).to_be_visible()
    button(page, "Try again").click()
    expect(page.get_by_text("The examination is complete")).to_be_visible()
    page.wait_for_timeout(1000)
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    assert spoken and all(s == 200 for s in spoken), spoken
    print("PASS final verdict recovered; audio served; no sideways scroll")

    # Microphone and audio failure paths (simulated in the page).
    for label, script, message in [
        ("permission denied",
         "navigator.mediaDevices.getUserMedia = () => Promise.reject(new DOMException('', 'NotAllowedError'))",
         "Microphone permission was denied"),
        ("no recording support", "window.MediaRecorder = undefined", "cannot record audio"),
        ("empty recording",
         "MediaRecorder.prototype.stop = function () { this.onstop() }",
         "No audio was captured"),
    ]:
        other = browser.new_page()
        other.add_init_script(script)
        other.route("**/voice/synthesize", lambda r: r.fulfill(
            status=502, json={"code": "TTS_FAILED", "message": "x", "retryable": True}))
        open_trial(other)
        expect(other.get_by_text("Audio failed")).to_be_visible()
        button(other, "Open microphone").click()
        button(other, "Start recording").click()
        if label == "empty recording":
            button(other, "Stop recording").click()
        expect(other.get_by_text(message)).to_be_visible()
        expect(button(other, "Type your answer instead")).to_be_visible()
        other.close()
        print("PASS", label, "+ TTS failure, typed fallback offered")

    assert not errors, errors
    browser.close()
