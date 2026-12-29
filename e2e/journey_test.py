
"""Register, examine with refresh during grading, read report, plan and retrial.
Providers faked. Uses API state to synchronize the grading refresh.
"""
import re
import sys
import time
import uuid

from playwright.sync_api import expect, sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:4173"


def wait_for_busy_answer(page, trial_id, timeout=10):
    """Wait until the server has persisted the answer and entered grading."""
    deadline = time.monotonic() + timeout
    last_state = None

    while time.monotonic() < deadline:
        response = page.request.get(f"{URL}/api/v1/trials/{trial_id}")

        if response.status != 200:
            raise AssertionError(
                f"Trial-state request returned {response.status}: "
                f"{response.text()}"
            )

        last_state = response.json()

        if last_state.get("stage") == "busy" and last_state.get("answer"):
            return last_state

        time.sleep(0.05)

    raise AssertionError(
        "Backend did not enter busy state with a persisted answer. "
        f"Last state: {last_state}"
    )


with sync_playwright() as p:
    browser = p.chromium.launch()
    context = browser.new_context()
    page = context.new_page()
    errors = []

    page.on("pageerror", lambda error: errors.append(str(error)))

    button = lambda name: page.get_by_role(
        "button", name=re.compile(name, re.I)
    ).first

    page.goto(URL)
    button("Create an account").click()
    page.get_by_label("Email").fill(f"{uuid.uuid4().hex}@x.io")
    page.get_by_label("Password").fill("password123")
    button("Continue").click()
    button("Dismiss").click()
    button("english").click()
    page.get_by_label("Public GitHub repository URL").fill(
        "https://github.com/o/r"
    )
    button("Open trial").click()

    # Wait for preparation and question generation to complete.
    expect(button("Type your answer instead")).to_be_visible(timeout=30000)

    trial_id = page.evaluate("localStorage.getItem('cc-trial')")
    assert trial_id, "Trial ID was not saved after the question appeared"

    for round_number in (1, 2, 3):
        toggle = button("Type your answer instead")
        expect(toggle).to_be_visible(timeout=30000)

        if round_number == 1:
            page.reload()
            expect(button("Type your answer instead")).to_be_visible(
                timeout=15000
            )
            print("OK refresh restored the question", flush=True)

        button("Type your answer instead").click()
        page.locator("textarea").fill(
            "It raises ValueError for a low value."
        )
        button("Submit answer|Confirm and submit").click()

        if round_number == 3:
            busy_state = wait_for_busy_answer(page, trial_id)
            print(
                "OK backend persisted the answer and entered busy state",
                f"(stage={busy_state['stage']})",
                flush=True,
            )

            page.reload()
            print("OK reloaded during confirmed grading", flush=True)

        expect(page.locator("[data-verdict]")).to_be_visible(timeout=20000)

        if round_number == 2:
            page.reload()
            expect(page.locator("[data-verdict]")).to_be_visible(
                timeout=15000
            )
            print("OK refresh restored the verdict", flush=True)

        if round_number < 3:
            button("Next round").click()

    print("OK three rounds", flush=True)

    button("Case files").click()
    page.locator("summary").first.click()
    expect(page.get_by_text("Study plan")).to_be_visible()
    button("Retest in 24 hours").click()
    expect(page.get_by_text("Retest due")).to_be_visible()
    print("OK report and deadline", flush=True)

    button("Start retrial").click()
    expect(button("Type your answer instead")).to_be_visible(
        timeout=30000
    )

    for round_number in (1, 2, 3):
        button("Type your answer instead").click()
        page.locator("textarea").fill(
            "It raises ValueError for a low value."
        )
        button("Submit answer|Confirm and submit").click()
        expect(page.locator("[data-verdict]")).to_be_visible(
            timeout=20000
        )

        if round_number < 3:
            button("Next round").click()

    button("Case files").click()
    expect(page.locator("summary")).to_have_count(2)
    page.locator("summary").first.click()
    expect(
        page.get_by_text(re.compile("Previous score"))
    ).to_be_visible()

    print("OK retrial completed and compared", flush=True)
    assert not errors, errors

    browser.close()
